"""Shell completion: ``dokimi completion bash|zsh|fish`` prints a script for that shell.

The scripts are generated from the CLI's own parser, so a command or flag added there is
completed without anyone editing a script, and a test loads each script in its shell to
keep it that way. Almost everything they offer comes from the shell alone, with no Python
start-up on each tab press: commands, flags, fixed and suggested values, files, kubeconfig
contexts (from ``kubectl``, if it is installed) and the cluster names in ``$DOKIMI_CLUSTER``
and in the run records under ``./results``. Run ids are the one exception: the ones worth
offering are in the cluster, so for those the scripts ask ``dokimi __complete``
(:mod:`dokimi.cli.suggestions`), which answers within a second or not at all.

Every option that takes a value needs a decision on what to offer for it, made here once:
files, directories, definitions, image components, suggestions, contexts, cluster names,
run ids, or nothing. An option nobody decided for is refused when the script is generated,
so it can't ship offering the wrong thing.
"""

from __future__ import annotations

import argparse
import enum
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from dokimi.cluster_name import CLUSTER_ENV_VAR
from dokimi.k8s.namespaces import namespace_for
from dokimi.model import DEFAULT_RESULTS_DIRECTORY, TestType
from dokimi.results import RUN_RECORD
from dokimi.run_images import COMPONENTS
from dokimi.service_account import DEFAULT_SERVICE_ACCOUNT

__all__ = ["SHELLS", "Argument", "Command", "UnclassifiedArgument", "commands", "script"]

#: The shells there is a script for. Native Windows isn't supported, so no PowerShell.
SHELLS = ("bash", "zsh", "fish")


class Values(enum.Enum):
    """What a value is completed with."""

    NONE = "none"
    """Something only the user knows: nothing is offered, not even files."""
    CHOICES = "choices"
    SUGGESTED = "suggested"
    """The likely values, such as the default; any other is as good."""
    FILE = "file"
    DIRECTORY = "directory"
    DEFINITION = "definition"
    """A test definition: ``.yaml``, ``.yml`` or ``.robot`` files, and directories."""
    IMAGE = "image"
    """``--image``'s ``COMPONENT=``, with the reference left to the user."""
    CONTEXT = "context"
    """The contexts in the kubeconfig the command line names, or else the default one."""
    CLUSTER = "cluster"
    """The name in ``$DOKIMI_CLUSTER``, and those the runs under ``./results`` used."""
    RUN_ID = "run-id"
    """The runs the command can act on, from ``dokimi __complete``."""


#: Positional arguments completed with something, by ``dest``. Only the positional: the
#: run id ``submit --run-id`` takes is a new one, which nothing can suggest.
_POSITIONAL = {
    "run_id": Values.RUN_ID,
}

#: Values completed with something, by the argument's ``dest``.
_COMPLETED = {
    "definition": Values.DEFINITION,
    "kubeconfig": Values.FILE,
    "results_directory": Values.DIRECTORY,
    "images": Values.IMAGE,
    "context": Values.CONTEXT,
    "cluster_name": Values.CLUSTER,
}

#: Values with likely answers to suggest, by ``dest``. Anything else may be typed instead.
_SUGGESTED: dict[str, tuple[str, ...]] = {
    "namespace": tuple(namespace_for(test_type.value) for test_type in TestType),
    "service_account": (DEFAULT_SERVICE_ACCOUNT,),
    "older_than": ("1h", "24h", "168h"),
}

#: Values only the user knows. Offering files for them would be wrong.
_FREE = frozenset(
    {
        "run_id",
        "image_override",
        "port",
    }
)

#: Definition files, by suffix.
_DEFINITION_SUFFIXES = ("yaml", "yml", "robot")

#: The run records the cluster names are read from, relative to where the shell is.
_RUN_RECORDS = f"{DEFAULT_RESULTS_DIRECTORY}/*/{RUN_RECORD}"

#: Prints the cluster each run record names. ``run.json`` is indented by two, so this
#: matches the run's own ``cluster`` and not the one nested under ``configuration``, with
#: or without a comma after it. A cluster name is lowercase letters, digits and hyphens,
#: so it needs no JSON unescaping. Basic regular expressions, for BSD sed as well as GNU.
_CLUSTER_SED = """sed -n 's/^  "cluster": "\\([a-z0-9-]*\\)",\\{0,1\\}$/\\1/p'"""


class UnclassifiedArgument(LookupError):
    """An option takes a value, and nobody decided what to complete it with."""


@dataclass(frozen=True)
class Argument:
    """One flag, with its aliases, or one positional argument."""

    flags: tuple[str, ...]
    """Empty for a positional argument."""
    name: str
    help: str
    takes_value: bool
    values: Values
    choices: tuple[str, ...] = ()
    suggestions: tuple[str, ...] = ()
    repeatable: bool = False
    optional: bool = False
    """For a positional argument: it may be left out."""
    ends_command: bool = False
    """``--help`` and ``--version``: nothing else follows them."""


@dataclass(frozen=True)
class Command:
    """A command and its arguments. The program itself is the command named ``""``."""

    name: str
    help: str
    arguments: tuple[Argument, ...]

    @property
    def flags(self) -> tuple[Argument, ...]:
        return tuple(argument for argument in self.arguments if argument.flags)

    @property
    def positionals(self) -> tuple[Argument, ...]:
        return tuple(argument for argument in self.arguments if not argument.flags)


def commands(parser: argparse.ArgumentParser) -> tuple[Command, ...]:
    """The program and every listed command, in the order ``--help`` lists them.

    A command added without ``help`` is unlisted, as ``execute`` is, and isn't completed.
    """
    program = Command("", "", _arguments(parser))
    listed: list[Command] = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for choice in action._choices_actions:
                subparser = action.choices[choice.dest]
                listed.append(Command(choice.dest, _one_line(choice.help), _arguments(subparser)))
    return (program, *listed)


def script(shell: str, parser: argparse.ArgumentParser) -> str:
    """The completion script for ``shell``, one of :data:`SHELLS`."""
    renderers: dict[str, Callable[[Sequence[Command]], str]] = {
        "bash": _bash,
        "zsh": _zsh,
        "fish": _fish,
    }
    return renderers[shell](commands(parser))


def _arguments(parser: argparse.ArgumentParser) -> tuple[Argument, ...]:
    return tuple(
        _argument(action)
        for action in parser._actions
        if not isinstance(action, argparse._SubParsersAction)
    )


def _argument(action: argparse.Action) -> Argument:
    takes_value = action.nargs != 0
    choices = tuple(str(choice) for choice in action.choices or ())
    suggestions: tuple[str, ...] = ()
    if not takes_value:
        values = Values.NONE
    elif choices:
        values = Values.CHOICES
    elif not action.option_strings and action.dest in _POSITIONAL:
        values = _POSITIONAL[action.dest]
    elif action.dest in _COMPLETED:
        values = _COMPLETED[action.dest]
    elif action.dest in _SUGGESTED:
        values = Values.SUGGESTED
        suggestions = _SUGGESTED[action.dest]
    elif action.dest in _FREE:
        values = Values.NONE
    else:
        flag = action.option_strings[-1] if action.option_strings else action.dest
        raise UnclassifiedArgument(
            f"{flag} takes a value, and shell completion doesn't know what to offer for it. "
            f"Add {action.dest!r} to _COMPLETED, _SUGGESTED or _FREE in {__name__}."
        )
    name = action.metavar if isinstance(action.metavar, str) else action.dest
    return Argument(
        flags=tuple(action.option_strings),
        name=name.lower().replace("_", "-"),
        help=_one_line(action.help),
        takes_value=takes_value,
        values=values,
        choices=choices,
        suggestions=suggestions,
        repeatable=isinstance(action, argparse._AppendAction),
        optional=not action.option_strings and action.nargs == "?",
        ends_command=isinstance(action, argparse._HelpAction | argparse._VersionAction),
    )


def _one_line(text: str | None) -> str:
    if text is None or text == argparse.SUPPRESS:
        return ""
    return " ".join(text.split())


def _image_prefixes() -> tuple[str, ...]:
    return tuple(f"{component}=" for component in sorted(COMPONENTS))


def _substitute(template: str, **more: str) -> str:
    """*template*, with what every script fills in, and *more*, in place of ``__NAME__``."""
    values = {
        "__IMAGES__": " ".join(_image_prefixes()),
        "__RUN_RECORDS__": _RUN_RECORDS,
        "__CLUSTER_ENV_VAR__": CLUSTER_ENV_VAR,
        "__CLUSTER_SED__": _CLUSTER_SED,
        **more,
    }
    for name, value in values.items():
        template = template.replace(name, value)
    return template


# --- bash -----------------------------------------------------------------------------
#
# Written for bash 3.2 as well, the version macOS still ships: no `mapfile`, and `compopt`
# only where it exists. Loaded with `eval`, because bash 3.2's `source <(...)` silently
# reads nothing. `=` is one of bash's word breaks, so `--to=yaml` reaches the
# function as `--to`, `=`, `yaml`.

_BASH_HEAD = """\
# bash completion for dokimi, printed by `dokimi completion bash`.
# Load it in the current shell with
#   eval "$(dokimi completion bash)"
# or save it as "dokimi" in bash-completion's completions directory.

# One completion per line on stdin, into COMPREPLY. A file name may contain spaces.
_dokimi_reply() {
    local line
    COMPREPLY=()
    while IFS= read -r line; do
        COMPREPLY+=("$line")
    done
}

# Quote what is offered as a file name, and end a directory with a slash. Bash 4 and
# newer only; on bash 3.2 a directory is offered without its slash.
_dokimi_filenames() {
    if type compopt >/dev/null 2>&1; then
        compopt -o filenames
    fi
    return 0
}

_dokimi_words() {
    _dokimi_reply < <(compgen -W "$1" -- "$cur")
}

_dokimi_files() {
    _dokimi_reply < <(compgen -f -- "$cur")
    _dokimi_filenames
}

_dokimi_directories() {
    _dokimi_reply < <(compgen -d -- "$cur")
    _dokimi_filenames
}

_dokimi_definitions() {
    _dokimi_reply < <(
        compgen -d -- "$cur"
__DEFINITION_GLOBS__
    )
    _dokimi_filenames
}

_dokimi_images() {
    _dokimi_words "__IMAGES__"
    if type compopt >/dev/null 2>&1; then
        compopt -o nospace
    fi
    return 0
}

# The value the line so far gives any of the options named, as `--option value` or
# `--option=value`, with a leading ~ expanded. Nothing if it gives none.
_dokimi_option() {
    local i j name
    for ((i = 1; i < COMP_CWORD - 1; i++)); do
        for name in "$@"; do
            if [[ "${COMP_WORDS[i]}" == "$name" ]]; then
                j=$((i + 1))
                if [[ "${COMP_WORDS[j]}" == "=" ]]; then
                    j=$((j + 1))
                fi
                if ((j < COMP_CWORD)); then
                    printf '%s\\n' "${COMP_WORDS[j]/#\\~/$HOME}"
                fi
                return 0
            fi
        done
    done
}

_dokimi_contexts() {
    local kubeconfig
    type kubectl >/dev/null 2>&1 || return 0
    kubeconfig="$(_dokimi_option --kubeconfig)"
    _dokimi_words "$(
        kubectl config get-contexts -o name ${kubeconfig:+--kubeconfig="$kubeconfig"} 2>/dev/null
    )"
}

_dokimi_clusters() {
    local record records=()
    for record in __RUN_RECORDS__; do
        if [[ -f "$record" ]]; then
            records+=("$record")
        fi
    done
    _dokimi_words "${__CLUSTER_ENV_VAR__-} $(
        if ((${#records[@]})); then
            __CLUSTER_SED__ "${records[@]}" | sort -u
        fi
    )"
}

# Asks dokimi, which looks in the cluster the line so far names. Newest first, where bash
# can keep an order: 4.4 and newer.
_dokimi_run_ids() {
    local options=() value
    value="$(_dokimi_option --namespace -n)"
    [[ -n "$value" ]] && options+=(--namespace "$value")
    value="$(_dokimi_option --kubeconfig)"
    [[ -n "$value" ]] && options+=(--kubeconfig "$value")
    value="$(_dokimi_option --context)"
    [[ -n "$value" ]] && options+=(--context "$value")
    _dokimi_words "$(
        dokimi __complete run-ids "$command" ${options[@]+"${options[@]}"} 2>/dev/null
    )"
    if type compopt >/dev/null 2>&1; then
        compopt -o nosort 2>/dev/null
    fi
    return 0
}

_dokimi() {
    local cur="${COMP_WORDS[COMP_CWORD]}" prev="" command="" i
    if ((COMP_CWORD > 0)); then
        prev="${COMP_WORDS[COMP_CWORD - 1]}"
    fi
    if [[ "$cur" == "=" ]]; then
        cur=""
    elif [[ "$prev" == "=" ]]; then
        prev=""
        if ((COMP_CWORD > 1)); then
            prev="${COMP_WORDS[COMP_CWORD - 2]}"
        fi
        # After `component=` in --image: the reference is the user's to type.
        if [[ "$prev" != -* ]]; then
            return 0
        fi
    fi
    for ((i = 1; i < COMP_CWORD; i++)); do
        case "${COMP_WORDS[i]}" in
            -*) ;;
            *)
                command="${COMP_WORDS[i]}"
                break
                ;;
        esac
    done

    case "$command" in
"""

_BASH_TAIL = """\
    esac
    return 0
}

complete -F _dokimi dokimi
"""


def _bash(commands: Sequence[Command]) -> str:
    globs = "\n".join(
        f"        compgen -f -X '!*.{suffix}' -- \"$cur\"" for suffix in _DEFINITION_SUFFIXES
    )
    head = _substitute(_BASH_HEAD, __DEFINITION_GLOBS__=globs)
    program, *listed = commands
    cases = [_bash_case('""', program, " ".join(command.name for command in listed))]
    cases.extend(_bash_case(command.name, command) for command in listed)
    return head + "".join(cases) + _BASH_TAIL


def _bash_case(pattern: str, command: Command, words: str = "") -> str:
    lines = [f"        {pattern})"]
    valued = [argument for argument in command.flags if argument.takes_value]
    # Every value nothing is offered for shares one branch: it only has to stop the flags
    # and files below from being offered as a value.
    free = [flag for argument in valued if not _bash_reply(argument) for flag in argument.flags]
    if valued:
        lines.append('            case "$prev" in')
        for argument in valued:
            reply = _bash_reply(argument)
            if reply:
                lines.append(f"                {'|'.join(argument.flags)})")
                lines.append(f"                    {reply}")
                lines.append("                    return 0")
                lines.append("                    ;;")
        if free:
            lines.append(f"                {'|'.join(free)})")
            lines.append("                    return 0")
            lines.append("                    ;;")
        lines.append("            esac")
    flags = " ".join(flag for argument in command.flags for flag in argument.flags)
    positional = next(iter(command.positionals), None)
    otherwise = f'_dokimi_words "{words}"' if words else _bash_reply(positional)
    lines.append('            if [[ "$cur" == -* ]]; then')
    lines.append(f'                _dokimi_words "{flags}"')
    if otherwise:
        lines.append("            else")
        lines.append(f"                {otherwise}")
    lines.append("            fi")
    lines.append("            ;;")
    return "\n".join(lines) + "\n"


def _bash_reply(argument: Argument | None) -> str:
    if argument is None:
        return ""
    return {
        Values.NONE: "",
        Values.CHOICES: f'_dokimi_words "{" ".join(argument.choices)}"',
        Values.SUGGESTED: f'_dokimi_words "{" ".join(argument.suggestions)}"',
        Values.FILE: "_dokimi_files",
        Values.DIRECTORY: "_dokimi_directories",
        Values.DEFINITION: "_dokimi_definitions",
        Values.IMAGE: "_dokimi_images",
        Values.CONTEXT: "_dokimi_contexts",
        Values.CLUSTER: "_dokimi_clusters",
        Values.RUN_ID: "_dokimi_run_ids",
    }[argument.values]


# --- zsh ------------------------------------------------------------------------------
#
# The usual `_arguments` form. The last lines make the file work both ways: autoloaded
# from $fpath, where zsh runs it as the body of `_dokimi`, and sourced, where it
# registers itself with `compdef`.

_ZSH_TAIL = """\
_dokimi_images() {
  compadd -S '' -- __IMAGES__
}

# The value the line so far gives any of the options named, unquoted and with a leading ~
# expanded. Nothing if it gives none. As `--option value` only: the specs above don't
# take `--option=value` either.
_dokimi_option() {
  local i name
  for ((i = 1; i < CURRENT - 1; i++)); do
    for name in "$@"; do
      if [[ $words[i] == $name ]]; then
        print -r -- ${${(Q)words[i + 1]}/#\\~/$HOME}
        return
      fi
    done
  done
}

_dokimi_contexts() {
  local kubeconfig
  local -a contexts
  (( $+commands[kubectl] )) || return 1
  kubeconfig=$(_dokimi_option --kubeconfig)
  contexts=(${(f)"$(
    kubectl config get-contexts -o name ${kubeconfig:+--kubeconfig=$kubeconfig} 2>/dev/null
  )"})
  compadd -- $contexts
}

_dokimi_clusters() {
  local -a records clusters
  records=(__RUN_RECORDS__(N.))
  clusters=(${__CLUSTER_ENV_VAR__:+$__CLUSTER_ENV_VAR__})
  if (( $#records )); then
    clusters+=(${(f)"$(__CLUSTER_SED__ $records)"})
  fi
  compadd -- ${(u)clusters}
}

# Asks dokimi, which looks in the cluster the line so far names. Newest first.
_dokimi_run_ids() {
  local -a options ids
  local value
  value=$(_dokimi_option --namespace -n)
  [[ -n $value ]] && options+=(--namespace $value)
  value=$(_dokimi_option --kubeconfig)
  [[ -n $value ]] && options+=(--kubeconfig $value)
  value=$(_dokimi_option --context)
  [[ -n $value ]] && options+=(--context $value)
  ids=(${(f)"$(dokimi __complete run-ids $words[1] $options 2>/dev/null)"})
  compadd -V run-ids -- $ids
}

if [ "$funcstack[1]" = "_dokimi" ]; then
  _dokimi "$@"
else
  compdef _dokimi dokimi
fi
"""


def _zsh(commands: Sequence[Command]) -> str:
    program, *listed = commands
    lines = [
        "#compdef dokimi",
        "# zsh completion for dokimi, printed by `dokimi completion zsh`.",
        "# Load it in the current shell with",
        "#   source <(dokimi completion zsh)",
        '# or save it as "_dokimi" in a directory on $fpath, before compinit runs.',
        "",
        "_dokimi() {",
        "  local curcontext=$curcontext state state_descr line",
        "  typeset -A opt_args",
        "",
        "  _arguments -C \\",
        *(f"    {_zsh_spec(argument)} \\" for argument in program.flags),
        "    '1: :_dokimi_commands' \\",
        "    '*:: :->command' && return",
        "",
        "  case $state in",
        "    command)",
        '      curcontext="${curcontext%:*:*}:dokimi-$words[1]:"',
        "      case $words[1] in",
    ]
    for command in listed:
        specs = [_zsh_spec(argument) for argument in command.arguments]
        lines.append(f"        {command.name})")
        lines.append("          _arguments \\")
        lines.extend(f"            {spec} \\" for spec in specs[:-1])
        lines.append(f"            {specs[-1]}")
        lines.append("          ;;")
    lines += [
        "      esac",
        "      ;;",
        "  esac",
        "}",
        "",
        "_dokimi_commands() {",
        "  local -a commands=(",
        *(f"    {_zsh_quote(f'{command.name}:{command.help}')}" for command in listed),
        "  )",
        "  _describe -t commands 'dokimi command' commands",
        "}",
        "",
    ]
    return "\n".join(lines) + "\n" + _substitute(_ZSH_TAIL)


def _zsh_spec(argument: Argument) -> str:
    action = {
        Values.NONE: " ",
        Values.CHOICES: f"({' '.join(argument.choices)})",
        Values.SUGGESTED: f"({' '.join(argument.suggestions)})",
        Values.FILE: "_files",
        Values.DIRECTORY: "_files -/",
        Values.DEFINITION: f'_files -g "*.({"|".join(_DEFINITION_SUFFIXES)})(-.)"',
        Values.IMAGE: "_dokimi_images",
        Values.CONTEXT: "_dokimi_contexts",
        Values.CLUSTER: "_dokimi_clusters",
        Values.RUN_ID: "_dokimi_run_ids",
    }[argument.values]
    if not argument.flags:
        colons = "::" if argument.optional else ":"
        return _zsh_quote(f"{colons}{argument.name}:{action}")
    description = argument.help
    for special in ("\\", "[", "]"):
        description = description.replace(special, "\\" + special)
    value = f":{argument.name}:{action}" if argument.takes_value else ""
    body = f"[{description}]{value}"
    if argument.ends_command:
        exclusions = "(- *)"
    elif len(argument.flags) > 1:
        exclusions = f"({' '.join(argument.flags)})"
    else:
        exclusions = ""
    if argument.repeatable:
        exclusions = "*"
    if len(argument.flags) == 1:
        return _zsh_quote(exclusions + argument.flags[0] + body)
    return f"{_zsh_quote(exclusions)}{{{','.join(argument.flags)}}}{_zsh_quote(body)}"


def _zsh_quote(text: str) -> str:
    if not text:
        return ""
    return "'" + text.replace("'", "'\\''") + "'"


# --- fish -----------------------------------------------------------------------------
#
# Files are offered only where an argument asks for them (`complete -f` turns them off
# for everything else). Definitions have a function of their own: fish's
# `__fish_complete_suffix` puts matching files first, but offers every other file too.

_FISH_FUNCTIONS = """\
function __dokimi_definitions
    # The word as typed, unescaped, so that `with\\ sp` finds "with space.yaml".
    set -l token (commandline -ct | string unescape)
    for path in "$token"*
        if test -d $path
            printf '%s/\\n' $path
        else if string match -qr '\\.(__SUFFIXES__)$' -- $path
            printf '%s\\n' $path
        end
    end
end

# The value the line so far gives any of the options named, as `--option value` or
# `--option=value`, with a leading ~ expanded. Nothing if it gives none.
function __dokimi_option
    set -l words (commandline -opc)
    set -l count (count $words)
    for i in (seq 2 $count)
        for name in $argv
            set -l value
            if test "x$words[$i]" = "x$name"
                test $i -lt $count; or return
                set value $words[(math $i + 1)]
            else if string match -q -- "$name=*" $words[$i]
                set value (string replace -- "$name=" '' $words[$i])
            else
                continue
            end
            # Never an empty list: `string` would read stdin instead.
            test -n "$value"; and string replace -r -- '^~' $HOME $value
            return
        end
    end
end

function __dokimi_contexts
    command -q kubectl; or return
    set -l kubeconfig (__dokimi_option --kubeconfig)
    if test -n "$kubeconfig"
        kubectl config get-contexts -o name --kubeconfig=$kubeconfig 2>/dev/null
    else
        kubectl config get-contexts -o name 2>/dev/null
    end
end

function __dokimi_clusters
    if test -n "$__CLUSTER_ENV_VAR__"
        echo $__CLUSTER_ENV_VAR__
    end
    set -l records __RUN_RECORDS__
    if set -q records[1]
        __CLUSTER_SED__ $records | sort -u
    end
end

# Asks dokimi, which looks in the cluster the line so far names. Newest first.
function __dokimi_run_ids
    set -l command
    for word in (commandline -opc)[2..-1]
        if not string match -q -- '-*' $word
            set command $word
            break
        end
    end
    set -l options
    set -l value (__dokimi_option --namespace -n)
    test -n "$value"; and set -a options --namespace $value
    set value (__dokimi_option --kubeconfig)
    test -n "$value"; and set -a options --kubeconfig $value
    set value (__dokimi_option --context)
    test -n "$value"; and set -a options --context $value
    dokimi __complete run-ids $command $options 2>/dev/null
end
"""


def _fish(commands: Sequence[Command]) -> str:
    program, *listed = commands
    lines = [
        "# fish completion for dokimi, printed by `dokimi completion fish`.",
        "# Load it in the current shell with",
        "#   dokimi completion fish | source",
        "# or save it as ~/.config/fish/completions/dokimi.fish.",
        "",
        _substitute(_FISH_FUNCTIONS, __SUFFIXES__="|".join(_DEFINITION_SUFFIXES)),
        "complete -c dokimi -f",
    ]
    for argument in program.flags:
        lines.append(_fish_line("__fish_use_subcommand", argument))
    for command in listed:
        lines.append(
            f"complete -c dokimi -n __fish_use_subcommand -a {command.name} "
            f"-d {_fish_quote(command.help)}"
        )
    for command in listed:
        condition = _fish_quote(f"__fish_seen_subcommand_from {command.name}")
        lines.extend(_fish_line(condition, argument) for argument in command.flags)
        lines.extend(
            f"complete -c dokimi -n {condition}{_fish_values(positional)}"
            for positional in command.positionals
            if positional.values is not Values.NONE
        )
    return "\n".join(lines) + "\n"


def _fish_line(condition: str, argument: Argument) -> str:
    names = " ".join(
        f"-l {flag[2:]}" if flag.startswith("--") else f"-s {flag[1:]}" for flag in argument.flags
    )
    values = _fish_values(argument) if argument.takes_value else ""
    return f"complete -c dokimi -n {condition} {names}{values} -d {_fish_quote(argument.help)}"


def _fish_values(argument: Argument) -> str:
    """What follows the names: whether a value is required, and what to offer for it."""
    return {
        Values.NONE: " -x",
        Values.CHOICES: f" -x -a {_fish_quote(' '.join(argument.choices))}",
        Values.SUGGESTED: f" -x -a {_fish_quote(' '.join(argument.suggestions))}",
        Values.FILE: " -r -F",
        Values.DIRECTORY: " -x -a '(__fish_complete_directories (commandline -ct))'",
        Values.DEFINITION: " -x -a '(__dokimi_definitions)'",
        Values.IMAGE: f" -x -a {_fish_quote(' '.join(_image_prefixes()))}",
        Values.CONTEXT: " -x -a '(__dokimi_contexts)'",
        Values.CLUSTER: " -x -a '(__dokimi_clusters)'",
        Values.RUN_ID: " -k -x -a '(__dokimi_run_ids)'",
    }[argument.values]


def _fish_quote(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"
