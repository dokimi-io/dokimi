"""A definition's labels and annotations: what it says about itself, kept with its results.

Both are maps of a key to a value, as on a Kubernetes object, and dokimi only carries them:
into the suite that runs, as Robot suite metadata, and into the run's result files, so
whatever a definition was tagged with, a ticket, a team, an environment, is still with its
results. Neither changes what a run does.

**Keys** are Kubernetes' qualified names, for labels and annotations alike: an optional
DNS-subdomain prefix and a slash, then a name of at most 63 letters, digits, ``-``, ``_``
and ``.``, starting and ending with a letter or digit.

**A label's value** is what Kubernetes allows: empty, or at most 63 of the same characters
as a name.

**An annotation's value** is free text within what the rendered suite carries verbatim:
letters, digits, single spaces and ``-_.:/()+,=?&@!*;'"<>[]~%#|``, starting with a letter
or digit, or empty. It is an allow-list for the reason :mod:`dokimi.model.definition` gives:
every value is written into a ``.robot`` suite, where ``\\``, ``{``, ``}`` and two spaces in
a row all mean something, and a value that needs escaping is not one a URL or a ticket needs
to have. ``#`` starts a comment only at the start of a cell, which a value can't, and ``|``
separates cells only in the pipe-separated format, which dokimi doesn't write, so both arrive
as written.

The patterns here are the published JSON Schema's too, and a test holds the two to each
other, so a value one accepts the other can't refuse.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from dokimi.model.errors import ConfigError

__all__ = [
    "ANNOTATION_VALUE",
    "LABEL_VALUE",
    "QUALIFIED_NAME",
    "check_annotations",
    "check_labels",
]

_NAME = r"[A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?"
_DNS_SUBDOMAIN = r"[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*"
#: The longest prefix a key may have, which a pattern can't say.
_PREFIX_MAX = 253

#: A label's or an annotation's key.
QUALIFIED_NAME = rf"^({_DNS_SUBDOMAIN}/)?{_NAME}$"
#: A label's value.
LABEL_VALUE = rf"^({_NAME})?$"

#: Escaped only where a character class needs it: editors compile this as an ECMA-262
#: regular expression with the `u` flag, where escaping anything else, `"` included, is
#: a syntax error.
_ANNOTATION_PUNCTUATION = r"""\-_.:/()+,=?&@!*;'"<>\[\]~%#|"""
#: An annotation's value: no space at either end, and never two in a row.
ANNOTATION_VALUE = (
    rf"^(?!.*  )([A-Za-z0-9]([A-Za-z0-9 {_ANNOTATION_PUNCTUATION}]*"
    rf"[A-Za-z0-9{_ANNOTATION_PUNCTUATION}])?)?$"
)

_QUALIFIED_NAME = re.compile(QUALIFIED_NAME)
_LABEL_VALUE = re.compile(LABEL_VALUE)
_ANNOTATION_VALUE = re.compile(ANNOTATION_VALUE)


def check_labels(labels: Mapping[str, str]) -> None:
    """Raise ``ConfigError`` for the first label whose key or value Kubernetes would refuse."""
    for key, value in labels.items():
        _check_key("label", key)
        if not isinstance(value, str) or not _LABEL_VALUE.fullmatch(value):
            raise ConfigError(
                f"label {key!r} has the value {value!r}, which is not a valid label value: "
                "empty, or at most 63 letters, digits, '-', '_' and '.', starting and ending "
                "with a letter or digit"
            )


def check_annotations(annotations: Mapping[str, str]) -> None:
    """Raise ``ConfigError`` for the first annotation whose key or value can't be carried."""
    for key, value in annotations.items():
        _check_key("annotation", key)
        if not isinstance(value, str) or not _ANNOTATION_VALUE.fullmatch(value):
            raise ConfigError(
                f"annotation {key!r} has the value {value!r}, which can't be carried into the "
                "suite that runs: use letters, digits, single spaces and "
                "-_.:/()+,=?&@!*;'\"<>[]~%#|, starting with a letter or digit"
            )


def _check_key(what: str, key: str) -> None:
    if (
        not isinstance(key, str)
        or not _QUALIFIED_NAME.fullmatch(key)
        or len(key.rpartition("/")[0]) > _PREFIX_MAX
    ):
        raise ConfigError(
            f"{what} key {key!r} is not a valid key: an optional DNS subdomain and '/', then "
            "at most 63 letters, digits, '-', '_' and '.', starting and ending with a letter "
            "or digit, such as 'team' or 'example.com/ticket'"
        )
