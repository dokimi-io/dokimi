"""Reading a YAML file of test definitions: each document in it, and no key twice.

PyYAML's ``safe_load`` keeps the last of two equal keys and drops the first without a
word, so a setting written twice runs with whichever came last. Here the documents are
composed first and every mapping is checked before anything is built, so a duplicate is
a ``ConfigError`` that names the key, where it is and both lines. A merge key, ``<<``, is
not a duplicate: overriding what it merges in is what it is for. Anchors and aliases are
resolved as usual.

A date stays the text it was written as, ``2026-12-05`` and not a ``date``: nothing in a
definition is a date, and a value is checked as what was written.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import yaml

from dokimi.model import ConfigError

__all__ = ["Document", "load_documents"]

_MERGE = "tag:yaml.org,2002:merge"
_TIMESTAMP = "tag:yaml.org,2002:timestamp"


@dataclass(frozen=True, slots=True)
class Document:
    """One document of a file, and the line it starts on, counted from 1."""

    content: Any
    line: int


class _Loader(yaml.SafeLoader):
    """The safe loader, without turning dates into dates."""


_Loader.yaml_implicit_resolvers = {
    first: [(tag, pattern) for tag, pattern in resolvers if tag != _TIMESTAMP]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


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
        if name is None:
            raise ConfigError(
                f"line {key.start_mark.line + 1}: a key in {path or 'the document'} is not "
                "text: keys are names, such as 'duration'"
            )
        line = key.start_mark.line + 1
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
