"""Authoring format plugins: ``parse()`` and ``render()``.

Robot and YAML are peer authoring formats, each a plugin against the canonical model.
Both are in Milestone-01, because the property that makes them
peers — no criterion expressible in one but not the other — is not a property a single
format can have.

Robot Framework's *parsing* API is imported inside
:mod:`dokimi.formats.robot_suite` only, and only when parsing is actually
called, so the core library stays importable without it.
Rendering needs no Robot at all.

Conversion between formats is a composition of two functions that already exist, rather
than a transformer per format pair::

    render_robot(parse_yaml(document))
    render_yaml(parse_robot(suite))

Both formats are versioned, by the format's own version rather than dokimi's, and
:mod:`dokimi.formats.versions` holds every version dokimi reads with its JSON Schema. A
renderer always writes the current version. ``parse``/``parse_file`` read exactly one
definition, which is what a run runs; ``parse_all``/``parse_file_all`` read every
definition a file holds.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from dokimi.formats.robot_suite import parse_robot, render_robot
from dokimi.formats.yaml_format import parse_yaml, parse_yaml_all, render_yaml, render_yaml_all
from dokimi.model import ConfigError, TestDefinition

__all__ = [
    "SUFFIXES",
    "parse",
    "parse_all",
    "parse_file",
    "parse_file_all",
    "parse_robot",
    "parse_yaml",
    "parse_yaml_all",
    "render_robot",
    "render_yaml",
    "render_yaml_all",
]

#: File suffixes each format claims.
SUFFIXES = {
    ".robot": "robot",
    ".yaml": "yaml",
    ".yml": "yaml",
}


def _parse_robot_all(source: str) -> tuple[TestDefinition, ...]:
    """A suite holds one test definition."""
    return (parse_robot(source),)


_PARSERS: dict[str, Callable[[str], tuple[TestDefinition, ...]]] = {
    "robot": _parse_robot_all,
    "yaml": parse_yaml_all,
}


def parse(source: str, fmt: str) -> TestDefinition:
    """Parse ``source``, which must hold exactly one definition, using the named format."""
    return _one(parse_all(source, fmt), "the document")


def parse_all(source: str, fmt: str) -> tuple[TestDefinition, ...]:
    """Parse every definition in ``source`` using the named format, in order."""
    parser = _PARSERS.get(fmt)
    if parser is None:
        raise ConfigError(
            f"unknown format {fmt!r}. Accepted formats are: "
            + ", ".join(repr(name) for name in sorted(_PARSERS))
        )
    return parser(source)


def parse_file(path: Path) -> TestDefinition:
    """Parse the one test definition a file holds, choosing the format from its suffix.

    What a run reads: a run runs one definition, so a file with several is refused here.
    """
    return _one(parse_file_all(path), repr(path.name))


def parse_file_all(path: Path) -> tuple[TestDefinition, ...]:
    """Parse every test definition in a file, choosing the format from its suffix."""
    fmt = SUFFIXES.get(path.suffix.lower())
    if fmt is None:
        raise ConfigError(
            f"cannot tell which format {path.name!r} is from its suffix. "
            f"Expected one of: {', '.join(sorted(SUFFIXES))}"
        )
    return parse_all(path.read_text(encoding="utf-8"), fmt)


def _one(definitions: tuple[TestDefinition, ...], what: str) -> TestDefinition:
    if len(definitions) != 1:
        raise ConfigError(
            f"{what} holds {len(definitions)} test definitions, and a run runs one. To run "
            "one of them, give it a file of its own; `dokimi validate` and `dokimi convert` "
            "read them all"
        )
    return definitions[0]
