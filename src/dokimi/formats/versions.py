"""The versions of the test definition format, each with the JSON Schema it is checked by.

A definition says which version it is written in, ``apiVersion: dokimi.io/v1alpha2``, and
that version is the definition format's own, not dokimi's: a new version of the format
comes with a new dokimi release, but most releases bring none.

**Every version dokimi still reads is in** :data:`VERSIONS`, oldest first, each with its
schema and the translation to the version after it. A definition is checked against the
schema of the version it says, and then translated, one version at a time, to the current
one, which is the only one the rest of dokimi reads. So a definition written for an older,
still supported version runs exactly as if it had been written in the current one, and the
file itself is left as it is. Adding a version is a schema, a translation from the version
before it, and a row here.

A translated definition is not checked against the newer schema again: it was valid in
its own version, and a newer one may be stricter about what it accepts, such as the
spelling of a value, without that ever refusing an older definition.

**The schemas are published**, under ``schemas/`` in this package and at their ``$id``, so
editors and CI can check a definition too. Unknown fields are refused, never ignored: a
misspelt rate must not become a test that ran at another rate and passed.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from importlib import resources
from typing import Any

from jsonschema import Draft202012Validator, ValidationError

from dokimi.model import ConfigError

__all__ = [
    "CURRENT",
    "KIND",
    "SUPPORTED",
    "V1ALPHA1",
    "V1ALPHA2",
    "VERSIONS",
    "Version",
    "check_supported",
    "current",
    "schema",
]

KIND = "NetworkTest"

#: dokimi 0.1's format: placement, test, monitoring, validation and results at the top.
V1ALPHA1 = "dokimi.io/v1alpha1"
#: The same under ``spec``, as on a Kubernetes object, with labels and annotations.
V1ALPHA2 = "dokimi.io/v1alpha2"

#: What a definition dokimi writes says, and what every other one is translated to.
CURRENT = V1ALPHA2

Document = dict[str, Any]


def _v1alpha1_to_v1alpha2(document: Mapping[str, Any]) -> Document:
    """Move what was at the top level under ``spec``. Nothing else changed."""
    spec = {key: document[key] for key in _V1ALPHA1_SPEC if key in document}
    return {
        "apiVersion": V1ALPHA2,
        "kind": document["kind"],
        "metadata": dict(document["metadata"]),
        "spec": spec,
    }


_V1ALPHA1_SPEC = ("placement", "test", "monitoring", "validation", "results")


@dataclass(frozen=True, slots=True)
class Version:
    """One version of the format that dokimi reads."""

    api_version: str
    #: The schema's file under ``schemas/`` in this package.
    schema_file: str
    #: Translates a document of this version into the next one. ``None`` for the current.
    upgrade: Callable[[Mapping[str, Any]], Document] | None


#: Every version dokimi reads, oldest first. The last is :data:`CURRENT`.
VERSIONS: tuple[Version, ...] = (
    Version(V1ALPHA1, "networktest-v1alpha1.json", _v1alpha1_to_v1alpha2),
    Version(V1ALPHA2, "networktest-v1alpha2.json", None),
)

#: The ``apiVersion`` values dokimi reads.
SUPPORTED: tuple[str, ...] = tuple(version.api_version for version in VERSIONS)


def check_supported(api_version: object) -> str:
    """*api_version* if dokimi reads it; otherwise a ``ConfigError`` naming those it does."""
    if api_version not in SUPPORTED:
        raise ConfigError(
            f"unsupported apiVersion {api_version!r}. This dokimi reads "
            f"{_listed(SUPPORTED)}, and writes {CURRENT!r}"
        )
    return str(api_version)


@functools.cache
def schema(api_version: str = CURRENT) -> Mapping[str, Any]:
    """The JSON Schema of *api_version*, as published."""
    version = _version(check_supported(api_version))
    text = resources.files(__package__).joinpath("schemas", version.schema_file).read_text("utf-8")
    loaded: dict[str, Any] = json.loads(text)
    return loaded


def current(document: object) -> Document:
    """*document*, checked against the schema of its own version, as the current version.

    Raises ``ConfigError`` naming every problem and where it is, such as
    ``spec.test.duraton``.
    """
    if not isinstance(document, dict):
        raise ConfigError("the document must be a mapping at the top level")
    for field in ("kind", "apiVersion"):
        if field not in document:
            raise ConfigError(
                f"the document is missing required field {field!r}. A test definition starts "
                f"with apiVersion: {CURRENT} and kind: {KIND}"
            )
    if document["kind"] != KIND:
        raise ConfigError(f"unsupported kind {document['kind']!r}, expected {KIND!r}")
    api_version = check_supported(document["apiVersion"])

    problems = sorted(
        _validator(api_version).iter_errors(document),
        key=lambda error: ([str(part) for part in error.absolute_path], error.message),
    )
    if problems:
        raise ConfigError(_describe(problems))

    translated: Document = document
    for version in VERSIONS[SUPPORTED.index(api_version) :]:
        if version.upgrade is not None:
            translated = version.upgrade(translated)
    return translated


def _version(api_version: str) -> Version:
    return VERSIONS[SUPPORTED.index(api_version)]


@functools.cache
def _validator(api_version: str) -> Draft202012Validator:
    return Draft202012Validator(schema(api_version))


# --- messages ------------------------------------------------------------------------
#
# jsonschema's own messages name the rule, "Additional properties are not allowed". These
# name the field and say what it should be instead, with the schema's own description of
# a value where the rule is a pattern.

_TYPES = {
    "object": "a mapping",
    "array": "a list",
    "string": "text",
    "number": "a number",
    "integer": "a whole number",
    "boolean": "true or false",
    "null": "empty",
}


def _describe(problems: Sequence[ValidationError]) -> str:
    messages = list(dict.fromkeys(_message(problem) for problem in problems))
    if len(messages) == 1:
        return messages[0]
    return f"{len(messages)} problems:\n" + "\n".join(f"  - {message}" for message in messages)


def _message(error: ValidationError) -> str:
    path = _path(error.absolute_path)
    where = path or "the document"
    rule = error.validator
    subschema = error.schema if isinstance(error.schema, Mapping) else {}
    # What failed and what the rule asked for; jsonschema types both loosely.
    instance: Any = error.instance
    expected: Any = error.validator_value
    if "propertyNames" in error.relative_schema_path:
        return f"{where}: the key {instance!r} is not {_description(subschema)}"
    if rule == "additionalProperties":
        accepted = sorted(subschema.get("properties", {}))
        unknown = sorted(str(key) for key in instance if key not in accepted)
        return (
            f"unknown field(s) in {where}: {_listed(unknown)}. "
            f"Accepted fields are: {_listed(accepted)}"
        )
    if rule == "required":
        missing = [field for field in expected if field not in instance]
        return f"{where} is missing required field(s) {_listed(missing)}"
    if rule == "type":
        types = expected
        names = [types] if isinstance(types, str) else list(types)
        return f"{where} must be {' or '.join(_TYPES.get(name, name) for name in names)}"
    if rule == "enum":
        return f"{where}: unknown value {instance!r}. Accepted values are: {_listed(expected)}"
    if rule == "const":
        return f"{where} must be {expected!r}"
    if rule == "minItems" and "description" in subschema:
        return f"{where} must be {_description(subschema)}"
    if rule in ("minLength", "minItems"):
        return f"{where} must not be empty"
    if rule == "exclusiveMinimum":
        return f"{where} must be greater than {expected}"
    if rule in ("pattern", "maxLength"):
        return f"{where}: {instance!r} is not {_description(subschema)}"
    return f"{where}: {error.message}"


def _path(parts: Iterable[str | int]) -> str:
    text = ""
    for part in parts:
        text += f"[{part}]" if isinstance(part, int) else f".{part}" if text else str(part)
    return text


def _description(subschema: Mapping[str, Any]) -> str:
    return str(subschema.get("description") or "valid here")


def _listed(values: Iterable[object]) -> str:
    return ", ".join(repr(value) for value in values)
