"""The YAML authoring format.

A definition is a Kubernetes-style object in the format's current version::

    apiVersion: dokimi.io/v1alpha2
    kind: NetworkTest
    metadata:
      name: ...
      labels: {...}
      annotations: {...}
    spec:
      placement: ...
      test: ...           # with the test type's own parameters, if any
      monitoring: ...
      validation: [...]
      results: ...

Reading one is three steps, each in its own module: the file's documents, with no key
twice (:mod:`dokimi.formats.yaml_documents`); each document checked against the JSON
Schema of the version it says and translated to the current one
(:mod:`dokimi.formats.versions`); and the canonical model built from that, here. A file may
hold several definitions, one per document.

**Unknown fields are refused, never ignored.** It matters for a measurement tool: a
silently ignored typo in ``targetBandwidth`` produces a test that ran at the wrong rate and
reported success.
"""

from __future__ import annotations

import textwrap
from decimal import Decimal, InvalidOperation
from typing import Any

import yaml

from dokimi.formats import versions
from dokimi.formats.yaml_documents import load_documents
from dokimi.model import (
    DEFAULT_RESULTS_DIRECTORY,
    Bandwidth,
    Comparison,
    ConfigError,
    Criterion,
    Duration,
    Metric,
    MonitoringMode,
    Protocol,
    Statistic,
    TestDefinition,
    TestType,
    Unit,
)
from dokimi.testtypes import check_parameters

__all__ = ["parse_yaml", "parse_yaml_all", "render_yaml", "render_yaml_all"]


def parse_yaml(source: str) -> TestDefinition:
    """Parse a YAML document holding exactly one test definition."""
    definitions = parse_yaml_all(source)
    if len(definitions) != 1:
        raise ConfigError(
            f"the document holds {len(definitions)} test definitions, where one is expected"
        )
    return definitions[0]


def parse_yaml_all(source: str) -> tuple[TestDefinition, ...]:
    """Parse every test definition in a YAML file, one per document, in order.

    A problem in one of several documents names which one, and the line it starts on.
    """
    documents = load_documents(source)
    if not documents:
        raise ConfigError("the document holds no test definition")
    definitions = []
    for number, document in enumerate(documents, start=1):
        try:
            definitions.append(_definition(versions.current(document.content)))
        except ConfigError as error:
            if len(documents) == 1:
                raise
            raise ConfigError(f"document {number} (line {document.line}): {error}") from error
    return tuple(definitions)


def _definition(document: dict[str, Any]) -> TestDefinition:
    """The model of a document in the current version, which its schema has checked.

    The checks here are what a translated older version may still get wrong, since it is
    checked by its own, looser schema, and what no schema can say, such as two equal
    nodes, which the model refuses.
    """
    metadata = document["metadata"]
    spec = document["spec"]

    placement = _mapping(spec, "placement", "spec")
    mode = _require(placement, "mode", "spec.placement")
    if mode != "explicit":
        raise ConfigError(
            f"placement mode {mode!r} is not available in this version, which resolves "
            "two explicitly named nodes. Other placement modes are planned"
        )
    test = _mapping(spec, "test", "spec")
    monitoring = spec.get("monitoring") or {}
    results = spec.get("results") or {}
    criteria = spec["validation"]

    definition = TestDefinition(
        name=str(_require(metadata, "name", "metadata")),
        source_node=str(_require(placement, "source", "spec.placement")),
        target_node=str(_require(placement, "target", "spec.placement")),
        test_type=TestType.parse(str(_require(test, "type", "spec.test"))),
        protocol=Protocol.parse(str(_require(test, "protocol", "spec.test"))),
        duration=Duration.parse(str(_require(test, "duration", "spec.test"))),
        target_bandwidth=Bandwidth.parse(str(_require(test, "targetBandwidth", "spec.test"))),
        criteria=tuple(_criterion(entry, index) for index, entry in enumerate(criteria)),
        monitoring_mode=(
            MonitoringMode.parse(str(monitoring["mode"]))
            if monitoring.get("mode") is not None
            else MonitoringMode.AUTO
        ),
        results_directory=str(results.get("directory") or DEFAULT_RESULTS_DIRECTORY),
        labels=dict(metadata.get("labels") or {}),
        annotations=dict(metadata.get("annotations") or {}),
        parameters=_parameters(test.get("parameters") or {}),
    )
    if definition.parameters:
        try:
            check_parameters(definition)
        except ConfigError as error:
            raise ConfigError(f"spec.test.parameters: {error}") from None
    return definition


def _parameters(written: dict[str, Any]) -> dict[str, str]:
    """``spec.test.parameters`` as text, which is what a test type parses.

    The schema allows a number too, so that ``warmup: 0`` needs no quotes; it is read as
    the text it was written as.
    """
    parameters = {}
    for name, value in written.items():
        if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
            raise ConfigError(f"spec.test.parameters.{name} must be a string or a number")
        parameters[str(name)] = str(value)
    return parameters


def render_yaml(definition: TestDefinition) -> str:
    """Render the canonical model as a YAML document in the format's current version.

    It is what makes conversion a composition of an existing parse and an existing
    render, and the round trip between the formats testable in both directions.

    Every value goes through the YAML emitter rather than into an f-string, so quoting is
    the emitter's job: a name like ``a: b`` comes out quoted instead of as a document that
    does not parse. Sections are emitted one at a time only to keep the blank line
    between them, which is how the documented example is laid out.
    """
    metadata: dict[str, Any] = {"name": definition.name}
    if definition.labels:
        metadata["labels"] = dict(definition.labels)
    if definition.annotations:
        metadata["annotations"] = dict(definition.annotations)
    spec: list[dict[str, Any]] = [
        {
            "placement": {
                "mode": "explicit",
                "source": definition.source_node,
                "target": definition.target_node,
            }
        },
        {
            "test": {
                "type": definition.test_type.value,
                "protocol": definition.protocol.value,
                "duration": str(definition.duration),
                "targetBandwidth": str(definition.target_bandwidth),
                **({"parameters": dict(definition.parameters)} if definition.parameters else {}),
            }
        },
        {"monitoring": {"mode": definition.monitoring_mode.value}},
        {"validation": [_criterion_record(criterion) for criterion in definition.criteria]},
        {"results": {"directory": definition.results_directory}},
    ]
    head: list[dict[str, Any]] = [
        {"apiVersion": versions.CURRENT, "kind": versions.KIND},
        {"metadata": metadata},
    ]
    return "\n".join(
        [
            *(_dump(section) for section in head),
            "spec:\n" + "\n".join(textwrap.indent(_dump(section), "  ") for section in spec),
        ]
    )


def render_yaml_all(definitions: tuple[TestDefinition, ...]) -> str:
    """Render several definitions as one YAML file, a document each."""
    return "---\n".join(render_yaml(definition) for definition in definitions)


def _dump(section: dict[str, Any]) -> str:
    return yaml.dump(section, Dumper=_Dumper, sort_keys=False, default_flow_style=False)


def _criterion_record(criterion: Criterion) -> dict[str, Any]:
    record: dict[str, Any] = {"metric": criterion.metric.value}
    if criterion.statistic is not None:
        record["statistic"] = criterion.statistic.value
    record["comparison"] = criterion.comparison.value
    record["threshold"] = criterion.threshold
    record["unit"] = criterion.unit.value
    return record


class _Dumper(yaml.SafeDumper):
    """The safe dumper, plus :class:`~decimal.Decimal` written as the number it is.

    A threshold is a Decimal so the number the user wrote survives unchanged. Emitting
    it as a float would reintroduce the binary-representation noise the Decimal exists
    to keep out; emitting it as a string would quote it.
    """

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        # Indent sequence items under their key, as the documented example does.
        super().increase_indent(flow, False)


def _represent_decimal(dumper: yaml.SafeDumper, value: Decimal) -> yaml.ScalarNode:
    tag = "int" if value == value.to_integral_value() and "E" not in str(value) else "float"
    return dumper.represent_scalar(f"tag:yaml.org,2002:{tag}", str(value))


_Dumper.add_representer(Decimal, _represent_decimal)


def _criterion(entry: object, index: int) -> Criterion:
    where = f"spec.validation[{index}]"
    if not isinstance(entry, dict):
        raise ConfigError(f"{where} must be a mapping")

    statistic_value = entry.get("statistic")
    statistic = None
    if statistic_value is not None:
        statistic = _enum(Statistic, str(statistic_value), "statistic", where)

    return Criterion(
        metric=Metric.parse(str(_require(entry, "metric", where))),
        comparison=_enum(
            Comparison, str(_require(entry, "comparison", where)), "comparison", where
        ),
        threshold=_decimal(_require(entry, "threshold", where), where),
        unit=Unit.parse(str(_require(entry, "unit", where))),
        statistic=statistic,
    )


def _require(mapping: dict[str, Any], key: str, where: str) -> Any:
    if key not in mapping or mapping[key] is None:
        raise ConfigError(f"{where} is missing required field {key!r}")
    return mapping[key]


def _mapping(document: dict[str, Any], key: str, where: str) -> dict[str, Any]:
    value = _require(document, key, where)
    if not isinstance(value, dict):
        raise ConfigError(f"{key!r} must be a mapping")
    return value


def _enum(enum_cls: Any, text: str, field_name: str, where: str) -> Any:
    for member in enum_cls:
        if member.value == text:
            return member
    raise ConfigError(
        f"{where}: unknown {field_name} {text!r}. Accepted values are: "
        + ", ".join(repr(m.value) for m in enum_cls)
    )


def _decimal(value: object, where: str) -> Decimal:
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise ConfigError(f"{where}: threshold {value!r} is not a number") from exc
