"""The test definition format's versions: their schemas, reading an older one, and YAML.

The schemas are what dokimi publishes, so they are held to the model: every value the
model accepts the schema accepts, spelled the same way. A definition written for 0.1,
``dokimi.io/v1alpha1``, runs exactly as the same definition in the current version would.
And YAML's own looseness is closed: a key written twice is an error, and a date stays text.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from dokimi.formats import (
    parse_all,
    parse_file,
    parse_file_all,
    parse_robot,
    parse_yaml,
    parse_yaml_all,
    render_robot,
    render_yaml,
    render_yaml_all,
    versions,
)
from dokimi.model import (
    Comparison,
    ConfigError,
    Metric,
    MonitoringMode,
    Protocol,
    Statistic,
    TestType,
    Unit,
)
from dokimi.model import definition as model
from dokimi.model.metadata import ANNOTATION_VALUE, LABEL_VALUE, QUALIFIED_NAME

REPOSITORY = Path(__file__).resolve().parent.parent
EXAMPLES = REPOSITORY / "examples"

#: dokimi 0.1's example, as 0.1 shipped it.
V1ALPHA1 = """\
apiVersion: dokimi.io/v1alpha1
kind: NetworkTest

metadata:
  name: worker-01-to-worker-02-udp

placement:
  mode: explicit
  source: worker-01
  target: worker-02

test:
  type: iperf2
  protocol: udp
  duration: 30s
  targetBandwidth: 1G

monitoring:
  mode: managed

validation:
  - metric: throughput
    comparison: atLeast
    threshold: 950
    unit: megabits per second
  - metric: packetLoss
    comparison: atMost
    threshold: 0
    unit: percent

results:
  directory: ./results
"""

#: The same definition in the current version.
V1ALPHA2 = """\
apiVersion: dokimi.io/v1alpha2
kind: NetworkTest
metadata:
  name: worker-01-to-worker-02-udp
spec:
  placement:
    mode: explicit
    source: worker-01
    target: worker-02
  test:
    type: iperf2
    protocol: udp
    duration: 30s
    targetBandwidth: 1G
  monitoring:
    mode: managed
  validation:
    - metric: throughput
      comparison: atLeast
      threshold: 950
      unit: megabits per second
    - metric: packetLoss
      comparison: atMost
      threshold: 0
      unit: percent
  results:
    directory: ./results
"""

#: A suite as 0.1 rendered it: no metadata at all.
SUITE_V1ALPHA1 = """\
*** Settings ***
Documentation       worker-01-to-worker-02-udp
Resource            resources/Dokimi.resource

*** Variables ***
${SOURCE_NODE}         worker-01
${TARGET_NODE}         worker-02
${TEST_TYPE}           iperf2
${PROTOCOL}            udp
${TEST_DURATION}       30s
${TARGET_BANDWIDTH}    1G
${MONITORING_MODE}     managed
${RESULTS_DIRECTORY}   ./results

*** Test Cases ***
worker-01-to-worker-02-udp
    Run Network Test
    ...    type=${TEST_TYPE}
    ...    protocol=${PROTOCOL}
    ...    source=${SOURCE_NODE}
    ...    target=${TARGET_NODE}
    ...    bandwidth=${TARGET_BANDWIDTH}
    ...    duration=${TEST_DURATION}

    Throughput Should Be     At Least    950    megabits per second
    Packet Loss Should Be    At Most     0      percent
"""


def _problem(source: str) -> str:
    with pytest.raises(ConfigError) as raised:
        parse_yaml_all(source)
    return str(raised.value)


# --- the schemas -------------------------------------------------------------------------


@pytest.mark.parametrize("api_version", versions.SUPPORTED)
def test_each_version_has_a_valid_schema_naming_it(api_version: str) -> None:
    schema = versions.schema(api_version)

    Draft202012Validator.check_schema(schema)
    name = api_version.removeprefix("dokimi.io/")
    assert schema["$id"] == f"https://dokimi.io/schemas/networktest/{name}.json"
    assert schema["properties"]["apiVersion"]["const"] == api_version


def test_the_versions_are_oldest_first_and_the_last_is_current() -> None:
    assert versions.SUPPORTED == ("dokimi.io/v1alpha1", "dokimi.io/v1alpha2")
    assert versions.SUPPORTED[-1] == versions.CURRENT
    assert [version.upgrade is None for version in versions.VERSIONS] == [False, True]


def test_the_current_schema_accepts_exactly_the_models_values() -> None:
    schema = versions.schema()
    spec = schema["properties"]["spec"]["properties"]
    test = spec["test"]["properties"]
    criterion = schema["$defs"]["criterion"]["properties"]

    assert test["type"]["enum"] == [member.value for member in TestType]
    assert test["protocol"]["enum"] == [member.value for member in Protocol]
    assert spec["monitoring"]["properties"]["mode"]["enum"] == [m.value for m in MonitoringMode]
    assert criterion["metric"]["enum"] == [member.value for member in Metric]
    assert criterion["statistic"]["enum"] == [member.value for member in Statistic]
    assert criterion["comparison"]["enum"] == [member.value for member in Comparison]
    assert criterion["unit"]["enum"] == [member.value for member in Unit]


def test_the_current_schemas_patterns_are_the_models() -> None:
    schema = versions.schema()
    test = schema["properties"]["spec"]["properties"]["test"]["properties"]
    metadata = schema["properties"]["metadata"]["properties"]

    assert test["duration"]["pattern"] == model._DURATION.pattern
    assert test["targetBandwidth"]["pattern"] == model._BANDWIDTH.pattern
    assert schema["$defs"]["node"]["pattern"] == model._DNS_1123_SUBDOMAIN.pattern
    assert schema["$defs"]["node"]["maxLength"] == model._DNS_1123_MAX
    assert schema["$defs"]["key"]["pattern"] == QUALIFIED_NAME
    assert metadata["labels"]["additionalProperties"]["pattern"] == LABEL_VALUE
    assert metadata["annotations"]["additionalProperties"]["pattern"] == ANNOTATION_VALUE


def _patterns(node: object, path: str = "") -> Iterator[tuple[str, str]]:
    """Every regular expression in a schema, with where it is: ``pattern`` values and
    ``patternProperties`` keys."""
    if isinstance(node, list):
        for index, item in enumerate(node):
            yield from _patterns(item, f"{path}[{index}]")
    elif isinstance(node, dict):
        for key, value in node.items():
            if key == "pattern" and isinstance(value, str):
                yield path, value
            elif key == "patternProperties" and isinstance(value, dict):
                yield from ((f"{path}/patternProperties", pattern) for pattern in value)
                yield from _patterns(value, f"{path}/{key}")
            else:
                yield from _patterns(value, f"{path}/{key}")


@pytest.mark.parametrize("version", versions.SUPPORTED)
def test_every_pattern_in_the_schemas_compiles_as_editors_compile_it(version: str) -> None:
    # Editors and most validators outside Python (yaml-language-server, ajv) compile a
    # schema's patterns as ECMA-262 regular expressions with the `u` flag. Python accepts
    # more: `(?P<name>…)` groups, and escaping a character like `"` in a class. Such a
    # pattern stops the schema loading in an editor, or is skipped there without a word.
    import regress

    refused = []
    for path, pattern in _patterns(versions.schema(version)):
        try:
            regress.Regex(pattern, "u")
        except regress.RegressError as exc:
            refused.append(f"{path}: {pattern!r}: {exc}")

    assert refused == []


@pytest.mark.parametrize("path", sorted(EXAMPLES.rglob("*.yaml")), ids=lambda path: path.name)
def test_every_example_passes_the_published_schema(path: Path) -> None:
    import yaml

    document = yaml.safe_load(path.read_text())

    assert document["apiVersion"] == versions.CURRENT
    Draft202012Validator(versions.schema()).validate(document)


def test_the_schemas_ship_in_the_package() -> None:
    folder = REPOSITORY / "src" / "dokimi" / "formats" / "schemas"

    assert sorted(path.name for path in folder.glob("*.json")) == sorted(
        version.schema_file for version in versions.VERSIONS
    )
    for path in folder.glob("*.json"):
        json.loads(path.read_text())


# --- reading an older version ------------------------------------------------------------


def test_a_v1alpha1_definition_reads_as_the_same_one_in_the_current_version() -> None:
    assert parse_yaml(V1ALPHA1) == parse_yaml(V1ALPHA2)


def test_a_v1alpha1_definition_is_translated_under_spec() -> None:
    import yaml

    translated = versions.current(yaml.safe_load(V1ALPHA1))

    assert translated == yaml.safe_load(V1ALPHA2)


def test_converting_a_v1alpha1_definition_writes_the_current_version() -> None:
    rendered = render_yaml(parse_yaml(V1ALPHA1))

    assert rendered.startswith(f"apiVersion: {versions.CURRENT}\n")
    assert parse_yaml(rendered) == parse_yaml(V1ALPHA1)


@pytest.mark.parametrize(
    ("change", "replacement"),
    [
        # What 0.1 accepted and the current version spells strictly.
        ("protocol: udp", "protocol: UDP"),
        ("unit: percent", "unit: Percent"),
        ("monitoring:\n  mode: managed", "monitoring:"),
        ("results:\n  directory: ./results", "results:"),
    ],
)
def test_a_v1alpha1_definition_keeps_what_0_1_accepted(change: str, replacement: str) -> None:
    assert parse_yaml(V1ALPHA1.replace(change, replacement)).name == "worker-01-to-worker-02-udp"


def test_the_current_version_refuses_a_value_spelt_differently() -> None:
    assert "unknown value 'UDP'" in _problem(V1ALPHA2.replace("protocol: udp", "protocol: UDP"))


def test_a_v1alpha1_definition_has_no_labels() -> None:
    source = V1ALPHA1.replace("  name: worker", "  labels:\n    team: netops\n  name: worker")

    assert "unknown field(s) in metadata: 'labels'" in _problem(source)


def test_a_misspelt_v1alpha1_field_is_still_refused() -> None:
    problem = _problem(V1ALPHA1.replace("targetBandwidth", "targetBandwith"))

    assert "unknown field(s) in test: 'targetBandwith'" in problem


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (V1ALPHA2.replace("v1alpha2", "v1beta1"), "unsupported apiVersion 'dokimi.io/v1beta1'"),
        (V1ALPHA2.replace("apiVersion: dokimi.io/v1alpha2\n", ""), "missing required field"),
        (V1ALPHA2.replace("kind: NetworkTest", "kind: Pod"), "unsupported kind 'Pod'"),
        ("- a\n- b\n", "must be a mapping at the top level"),
    ],
)
def test_a_document_that_is_no_supported_definition_is_refused(source: str, expected: str) -> None:
    problem = _problem(source)

    assert expected in problem
    if "apiVersion" in expected:
        assert "'dokimi.io/v1alpha1', 'dokimi.io/v1alpha2'" in problem


# --- what a problem says ----------------------------------------------------------------


def test_a_misspelt_field_names_where_it_is() -> None:
    problem = _problem(V1ALPHA2.replace("duration:", "duraton:"))

    assert "unknown field(s) in spec.test: 'duraton'" in problem
    assert "spec.test is missing required field(s) 'duration'" in problem


@pytest.mark.parametrize(
    ("change", "replacement", "expected"),
    [
        ("duration: 30s", "duration: 30 s", "spec.test.duration: '30 s' is not a duration"),
        ("source: worker-01", "source: Worker_01", "spec.placement.source: 'Worker_01' is not"),
        ("threshold: 950", "threshold: lots", "spec.validation[0].threshold must be a number"),
        ("unit: percent", "unit: per cent", "spec.validation[1].unit: unknown value 'per cent'"),
        ("  validation:\n", "  validation: []\n  old:\n", "unknown field(s) in spec: 'old'"),
        ("targetBandwidth: 1G", "targetBandwidth: 0", "must be greater than 0"),
    ],
)
def test_every_problem_names_its_field(change: str, replacement: str, expected: str) -> None:
    assert expected in _problem(V1ALPHA2.replace(change, replacement))


def test_several_problems_are_listed_together() -> None:
    source = V1ALPHA2.replace("protocol: udp", "protocol: sctp").replace("30s", "soon")

    problem = _problem(source)

    assert problem.startswith("2 problems:\n  - ")
    assert "spec.test.duration" in problem
    assert "spec.test.protocol" in problem


def test_an_empty_validation_list_is_named() -> None:
    source = V1ALPHA2.split("  validation:")[0] + "  validation: []\n"

    assert "spec.validation must be a non-empty list of criteria" in _problem(source)


# --- YAML: duplicate keys, dates, documents ---------------------------------------------


@pytest.mark.parametrize(
    ("change", "replacement", "expected"),
    [
        (
            "    protocol: udp\n",
            "    protocol: udp\n    protocol: tcp\n",
            "duplicate key 'protocol' in spec.test on line 13: it is already set on line 12",
        ),
        (
            "kind: NetworkTest\n",
            "kind: NetworkTest\nkind: NetworkTest\n",
            "duplicate key 'kind' in the document on line 3",
        ),
        (
            "      unit: percent\n",
            "      unit: percent\n      unit: percent\n",
            "duplicate key 'unit' in spec.validation[1]",
        ),
    ],
)
def test_a_key_written_twice_is_refused_with_where_and_both_lines(
    change: str, replacement: str, expected: str
) -> None:
    assert expected in _problem(V1ALPHA2.replace(change, replacement))


def test_a_merge_key_is_no_duplicate() -> None:
    source = V1ALPHA2.replace(
        "  test:\n    type: iperf2\n    protocol: udp\n",
        "  test:\n    <<: {type: iperf2, protocol: tcp}\n    protocol: udp\n",
    )

    assert parse_yaml(source).protocol is Protocol.UDP


def test_a_date_stays_the_text_it_was_written_as() -> None:
    source = V1ALPHA2.replace("name: worker-01-to-worker-02-udp", "name: 2026-12-05")

    assert parse_yaml(source).name == "2026-12-05"


def test_plain_values_are_read_as_yaml_1_2_reads_them() -> None:
    # YAML 1.1, PyYAML's own, reads on/yes as true and 1:30 as 90; an editor reads 1.2.
    definition = parse_yaml(
        _with_metadata("    on: yes\n    off: no\n", "    window: 1:30\n").replace(
            "threshold: 950", "threshold: 0950"
        )
    )

    assert dict(definition.labels) == {"on": "yes", "off": "no"}
    assert dict(definition.annotations) == {"window": "1:30"}
    assert definition.criteria[0].threshold == 950


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        (
            "123",
            "line 6: the key 123 in metadata.labels is read as a number, and keys are text: "
            "quote it, as '123'",
        ),
        ("true", "the key true in metadata.labels is read as true or false"),
        ("null", "the key null in metadata.labels is read as empty"),
    ],
)
def test_a_key_that_is_not_text_says_to_quote_it(key: str, expected: str) -> None:
    assert expected in _problem(_with_metadata(f"    {key}: netops\n"))
    assert parse_yaml(_with_metadata(f"    '{key}': netops\n")).labels == {key: "netops"}


def test_what_dokimi_writes_reads_back_as_the_same_text() -> None:
    # Text that either YAML version would read as something else is written quoted.
    labels = {"on": "yes", "a": "1e3", "b": "0o17", "c": "0950", "d": "true"}
    definition = replace(parse_yaml(V1ALPHA2), labels=labels)

    assert parse_yaml(render_yaml(definition)) == definition


def test_a_file_may_hold_several_definitions_in_order() -> None:
    second = V1ALPHA2.replace("protocol: udp", "protocol: tcp").replace("-udp\n", "-tcp\n")

    definitions = parse_yaml_all(V1ALPHA2 + "---\n" + V1ALPHA1.replace("-udp\n", "-old\n"))
    both = parse_yaml_all(V1ALPHA2 + "---\n" + second + "---\n")

    assert [definition.name for definition in definitions] == [
        "worker-01-to-worker-02-udp",
        "worker-01-to-worker-02-old",
    ]
    assert [definition.protocol for definition in both] == [Protocol.UDP, Protocol.TCP]


def test_a_problem_in_one_of_several_names_the_document_and_its_line() -> None:
    broken = V1ALPHA2.replace("worker-02", "worker-01")

    problem = _problem(V1ALPHA2 + "---\n" + broken)

    assert problem.startswith("document 2 (line 29): ")
    assert "two distinct nodes" in problem


def test_a_file_without_a_definition_is_refused() -> None:
    assert "holds no test definition" in _problem("# nothing here\n")


def test_what_a_run_reads_must_hold_exactly_one(tmp_path: Path) -> None:
    path = tmp_path / "tests.yaml"
    path.write_text(V1ALPHA2 + "---\n" + V1ALPHA2)

    assert len(parse_file_all(path)) == 2
    with pytest.raises(ConfigError, match="'tests.yaml' holds 2 test definitions, and a run"):
        parse_file(path)
    with pytest.raises(ConfigError, match="holds 2 test definitions"):
        parse_yaml(V1ALPHA2 + "---\n" + V1ALPHA2)


def test_several_definitions_render_as_several_documents() -> None:
    definitions = parse_yaml_all(V1ALPHA2 + "---\n" + V1ALPHA1)

    assert parse_yaml_all(render_yaml_all(definitions)) == definitions


# --- labels and annotations -------------------------------------------------------------


def _with_metadata(labels: str = "", annotations: str = "") -> str:
    block = "  name: worker-01-to-worker-02-udp\n"
    if labels:
        block += f"  labels:\n{labels}"
    if annotations:
        block += f"  annotations:\n{annotations}"
    return V1ALPHA2.replace("  name: worker-01-to-worker-02-udp\n", block)


def test_labels_and_annotations_are_read_in_their_order() -> None:
    definition = parse_yaml(
        _with_metadata("    team: netops\n    example.com/env: lab\n", "    ticket: NET-1\n")
    )

    assert list(definition.labels.items()) == [("team", "netops"), ("example.com/env", "lab")]
    assert dict(definition.annotations) == {"ticket": "NET-1"}


@pytest.mark.parametrize(
    ("labels", "annotations", "expected"),
    [
        ("    -team: x\n", "", "metadata.labels: the key '-team' is not a key"),
        ("    team: net ops\n", "", "metadata.labels.team: 'net ops' is not a label value"),
        ("    team: 1\n", "", "metadata.labels.team must be text"),
        ("", "    note: '#1'\n", "metadata.annotations.note: '#1' is not an annotation value"),
        ("", "    note: a {b}\n", "is not an annotation value"),
        ("", "    note: a  b\n", "is not an annotation value"),
        ("", "    note: a \\ b\n", "is not an annotation value"),
        ("", "    note: a }\n", "is not an annotation value"),
    ],
)
def test_a_label_or_annotation_kubernetes_or_the_suite_cant_take_is_refused(
    labels: str, annotations: str, expected: str
) -> None:
    assert expected in _problem(_with_metadata(labels, annotations))


def test_an_annotation_may_hold_a_hash_and_a_pipe() -> None:
    # Robot reads neither in a value: # only starts a comment at the start of a cell, and |
    # only separates cells in the pipe-separated format.
    definition = parse_yaml(
        _with_metadata(
            "",
            "    see: 'see #12'\n    link: https://x/issues/5#issuecomment-1\n    either: a | b\n",
        )
    )

    assert dict(definition.annotations) == {
        "see": "see #12",
        "link": "https://x/issues/5#issuecomment-1",
        "either": "a | b",
    }
    assert parse_yaml(render_yaml(definition)) == definition


@pytest.mark.requires_robot
def test_a_hash_and_a_pipe_reach_the_suite_as_written() -> None:
    from robot.api import TestSuite  # noqa: PLC0415 - only with Robot installed

    annotations = {"see": "see #12", "either": "a | b # c"}
    definition = replace(parse_yaml(V1ALPHA2), annotations=annotations)
    suite = render_robot(definition)

    assert parse_robot(suite) == definition
    metadata = TestSuite.from_string(suite).metadata
    assert metadata["annotation:see"] == "see #12"
    assert metadata["annotation:either"] == "a | b # c"


def test_a_definition_can_be_hashed() -> None:
    definition = parse_yaml(_with_metadata("    team: netops\n", "    ticket: NET-1\n"))

    assert definition in {definition}


@pytest.mark.parametrize(
    ("labels", "annotations", "expected"),
    [
        ({"-team": "x"}, {}, "label key '-team' is not a valid key"),
        ({"team": "x" * 64}, {}, "is not a valid label value"),
        ({f"{'a' * 254}/team": "x"}, {}, "is not a valid key"),
        ({}, {"note": "a\nb"}, "can't be carried into the suite"),
        ({}, {"note": "trailing\n"}, "can't be carried into the suite"),
    ],
)
def test_the_model_refuses_them_too_whatever_the_format(
    labels: dict[str, str], annotations: dict[str, str], expected: str
) -> None:
    definition = parse_yaml(V1ALPHA2)

    with pytest.raises(ConfigError, match=expected):
        replace(definition, labels=labels, annotations=annotations)


# --- the Robot format --------------------------------------------------------------------


def _suite_with(*metadata: str) -> str:
    lines = "".join(f"Metadata            {entry}\n" for entry in metadata)
    return SUITE_V1ALPHA1.replace(
        "Resource            resources/", f"{lines}Resource            resources/"
    )


@pytest.mark.requires_robot
def test_a_suite_without_an_api_version_is_read_as_v1alpha1() -> None:
    assert parse_robot(SUITE_V1ALPHA1) == parse_yaml(V1ALPHA1)


@pytest.mark.requires_robot
def test_a_suite_carries_labels_and_annotations_as_metadata() -> None:
    suite = _suite_with(
        "apiVersion    dokimi.io/v1alpha2",
        "label:team    netops",
        "label:empty",
        "annotation:ticket    NET-1",
    )

    definition = parse_robot(suite)

    assert dict(definition.labels) == {"team": "netops", "empty": ""}
    assert dict(definition.annotations) == {"ticket": "NET-1"}
    assert parse_robot(render_robot(definition)) == definition
    assert parse_yaml(render_yaml(definition)) == definition


@pytest.mark.requires_robot
@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        (("label:team    netops",), "line 3: Metadata label:team needs a suite written for"),
        (("apiVersion    dokimi.io/v9",), "line 3: unsupported apiVersion 'dokimi.io/v9'"),
        (("apiVersion    dokimi.io/v1alpha2", "owner    me"), "line 4: unknown metadata 'owner'"),
        (
            ("apiVersion    dokimi.io/v1alpha2", "label:a    x", "label:a    y"),
            "line 5: Metadata label:a is set twice, first on line 4",
        ),
        (
            ("apiVersion    dokimi.io/v1alpha2", "annotation:note    a    b"),
            "can't be carried into the suite",
        ),
    ],
)
def test_suite_metadata_dokimi_cant_carry_is_refused(
    metadata: tuple[str, ...], expected: str
) -> None:
    with pytest.raises(ConfigError, match=expected):
        parse_robot(_suite_with(*metadata))


@pytest.mark.requires_robot
def test_a_suite_holds_one_definition() -> None:
    assert len(parse_all(SUITE_V1ALPHA1, "robot")) == 1


def test_the_robot_format_writes_the_current_version() -> None:
    rendered = render_robot(parse_yaml(V1ALPHA1))

    assert f"Metadata            apiVersion    {versions.CURRENT}\n" in rendered
