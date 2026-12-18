"""Reading a YAML file of test definitions: each document in it, and no key twice.

PyYAML's ``safe_load`` keeps the last of two equal keys and drops the first without a
word, so a setting written twice runs with whichever came last. Here the documents are
composed first and every mapping is checked before anything is built, so a duplicate is
a ``ConfigError`` that names the key, where it is and both lines. A merge key, ``<<``, is
not a duplicate: overriding what it merges in is what it is for. Anchors and aliases are
resolved as usual.

Plain values are read as YAML 1.2 reads them, as the YAML language server in an editor
does, not as PyYAML's YAML 1.1:

- only ``true`` and ``false`` are booleans, so ``on``, ``off``, ``yes`` and ``no`` stay text,
  as a key or a value;
- a number is decimal, ``0o`` octal or ``0x`` hexadecimal, so ``1:30`` stays text instead
  of becoming 90 seconds, and ``010`` is ten;
- a date stays the text it was written as, ``2026-12-05`` and not a ``date``: nothing in a
  definition is a date.

So a value is checked as what was written, and an editor checking against the schema and
dokimi agree on what a file says. A key that is still not text, such as ``123`` or
``true``, is refused with its line and the quotes that make it text.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import yaml

from dokimi.model import ConfigError

__all__ = ["CORE_RESOLVERS", "Document", "load_documents"]

_MERGE = "tag:yaml.org,2002:merge"
_TIMESTAMP = "tag:yaml.org,2002:timestamp"
_BOOL = "tag:yaml.org,2002:bool"
_INT = "tag:yaml.org,2002:int"
_FLOAT = "tag:yaml.org,2002:float"
_NULL = "tag:yaml.org,2002:null"
_STR = "tag:yaml.org,2002:str"

#: What a plain scalar of each kind is called in a message about a key.
_KINDS = {_BOOL: "true or false", _INT: "a number", _FLOAT: "a number", _NULL: "empty"}


@dataclass(frozen=True, slots=True)
class Document:
    """One document of a file, and the line it starts on, counted from 1."""

    content: Any
    line: int


class _Loader(yaml.SafeLoader):
    """The safe loader, resolving plain values as YAML 1.2's core schema does."""


#: YAML 1.2's core schema for booleans and numbers: the tag, the pattern a plain scalar
#: matches, and the characters it can start with. The writer quotes a text that matches one,
#: so what it writes reads back as the same text.
CORE_RESOLVERS: tuple[tuple[str, re.Pattern[str], list[str]], ...] = (
    (_BOOL, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")),
    (_INT, re.compile(r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$"), list("-+0123456789")),
    (
        _FLOAT,
        re.compile(
            r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?"
            r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$"
        ),
        list("-+0123456789."),
    ),
)

# PyYAML's own booleans, numbers and dates are YAML 1.1's; these are replaced.
_Loader.yaml_implicit_resolvers = {
    first: [
        (tag, pattern) for tag, pattern in resolvers if tag not in (_TIMESTAMP, _BOOL, _INT, _FLOAT)
    ]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
for _tag, _pattern, _first in CORE_RESOLVERS:
    _Loader.add_implicit_resolver(_tag, _pattern, _first)


def _construct_int(loader: _Loader, node: yaml.ScalarNode) -> int:
    """A YAML 1.2 integer: decimal even with a leading zero, or ``0o`` and ``0x``."""
    value = str(loader.construct_scalar(node))
    if value.startswith("0o"):
        return int(value[2:], 8)
    if value.startswith("0x"):
        return int(value[2:], 16)
    return int(value, 10)


_Loader.add_constructor(_INT, _construct_int)


def load_documents(source: str) -> list[Document]:
    """Every non-empty document in *source*, in order. Raises ``ConfigError``."""
    loader = _Loader(source)
    try:
        documents = []
        while loader.check_node():
            node = loader.get_node()
            if node is None:
                continue
            _check_keys(node, "", set())
            content = loader.construct_document(node)
            if content is not None:
                documents.append(Document(content, node.start_mark.line + 1))
        return documents
    except yaml.YAMLError as error:
        raise ConfigError(f"the document is not valid YAML: {error}") from error
    finally:
        loader.dispose()


def _check_keys(node: yaml.Node, path: str, seen: set[int]) -> None:
    """Refuse a key that a mapping in *node* has twice. *seen* stops at recursive aliases."""
    if id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            _check_keys(item, f"{path}[{index}]", seen)
        return
    if not isinstance(node, yaml.MappingNode):
        return
    first: dict[str, int] = {}
    for key, value in _entries(node):
        name = key.value if isinstance(key, yaml.ScalarNode) else None
        line = key.start_mark.line + 1
        if name is None:
            raise ConfigError(
                f"line {line}: a key in {path or 'the document'} is not text: keys are "
                "names, such as 'duration'"
            )
        if key.tag != _STR and key.tag in _KINDS and name:
            raise ConfigError(
                f"line {line}: the key {name} in {path or 'the document'} is read as "
                f"{_KINDS[key.tag]}, and keys are text: quote it, as '{name}'"
            )
        if name in first:
            raise ConfigError(
                f"duplicate key {name!r} in {path or 'the document'} on line {line}: it is "
                f"already set on line {first[name]}, and only one of the two would be used"
            )
        first[name] = line
        _check_keys(value, f"{path}.{name}" if path else name, seen)


def _entries(node: yaml.MappingNode) -> Iterator[tuple[yaml.Node, yaml.Node]]:
    for key, value in node.value:
        if key.tag == _MERGE:
            continue
        yield key, value
