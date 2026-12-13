"""A test type's own parameters in the definition, ``spec.test.parameters`` (M2-02).

``iperf2``'s warm-up is the first: set in YAML and in Robot, checked against the test type's
own list with errors that name it, and recorded with the run as it ran, ``0s`` when
disabled. That it reaches the workload is in ``test_execution.py`` and
``test_robot_execution.py``.
"""

from __future__ import annotations

import dataclasses

import pytest

from dokimi.formats import parse_robot, parse_yaml, render_robot, render_yaml
from dokimi.formats.robot_suite import PARAMETERS_ARGUMENT
from dokimi.k8s.deadlines import DEFAULT_WARMUP_SECONDS
from dokimi.k8s.manifests import job_deadline_seconds
from dokimi.model import ConfigError, TestDefinition
from dokimi.testtypes import check_parameters, type_parameters, warmup_seconds_for

YAML = """\
apiVersion: dokimi.io/v1alpha2
kind: NetworkTest
metadata:
  name: warm-up-set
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
{parameters}
  validation:
    - metric: throughput
      comparison: atLeast
      threshold: 950
      unit: megabits per second
"""


def _yaml(parameters: str = "") -> str:
    indented = "\n".join(f"    {line}" for line in parameters.splitlines())
    return YAML.format(parameters=indented)


def _with(**parameters: str) -> TestDefinition:
    return dataclasses.replace(parse_yaml(_yaml()), parameters=parameters)


# -- YAML -----------------------------------------------------------------------------


def test_the_warm_up_is_set_in_yaml() -> None:
    definition = parse_yaml(_yaml("parameters:\n  warmup: 5s"))

    assert definition.parameters == {"warmup": "5s"}
    assert warmup_seconds_for(definition) == 5.0


def test_a_number_needs_no_quotes() -> None:
    assert parse_yaml(_yaml("parameters:\n  warmup: 0")).parameters == {"warmup": "0"}


def test_without_parameters_the_test_types_defaults_apply() -> None:
    definition = parse_yaml(_yaml())

    assert definition.parameters == {}
    assert warmup_seconds_for(definition) == DEFAULT_WARMUP_SECONDS
    assert "parameters" not in render_yaml(definition)


def test_parameters_round_trip_through_yaml() -> None:
    definition = parse_yaml(_yaml("parameters:\n  warmup: 0s"))

    assert parse_yaml(render_yaml(definition)) == definition
    assert "    parameters:\n      warmup: 0s\n" in render_yaml(definition)


# -- what the test type accepts -------------------------------------------------------


def test_an_unknown_parameter_names_the_test_type_and_what_it_accepts() -> None:
    with pytest.raises(ConfigError) as caught:
        parse_yaml(_yaml("parameters:\n  warmpu: 5s"))

    assert str(caught.value) == (
        "spec.test.parameters: iperf2 does not accept the parameter(s) warmpu. "
        "Accepted parameters are: warmup"
    )


def test_a_value_the_test_type_refuses_names_it_and_the_parameter() -> None:
    with pytest.raises(ConfigError, match=r"^spec\.test\.parameters: iperf2 parameter 'warmup'"):
        parse_yaml(_yaml("parameters:\n  warmup: soon"))


def test_a_negative_warm_up_is_refused() -> None:
    with pytest.raises(ConfigError, match="iperf2 parameter 'warmup' is '-5s'"):
        check_parameters(_with(warmup="-5s"))


@pytest.mark.parametrize("field", ["protocol", "duration", "targetBandwidth"])
def test_a_field_of_the_test_is_refused_as_a_parameter(field: str) -> None:
    with pytest.raises(ConfigError, match=f"iperf2 takes '{field}' as a field of the test"):
        parse_yaml(_yaml(f"parameters:\n  {field}: 1s"))


@pytest.mark.parametrize(
    ("parameters", "expected"),
    [
        ("parameters:\n  warmup: true", "spec.test.parameters.warmup"),
        ("parameters:\n  warmup: 5 s", "spec.test.parameters.warmup"),
        ("parameters:\n  Warmup: 5s", "spec.test.parameters"),
        ("parameters: 5s", "spec.test.parameters"),
    ],
)
def test_the_schema_refuses_what_is_no_parameter(parameters: str, expected: str) -> None:
    with pytest.raises(ConfigError, match=expected.replace(".", r"\.")):
        parse_yaml(_yaml(parameters))


@pytest.mark.parametrize(("name", "value"), [("Warmup", "5s"), ("warmup", "5 s"), ("w", "${x}")])
def test_the_model_refuses_a_parameter_the_suite_could_not_carry(name: str, value: str) -> None:
    with pytest.raises(ConfigError, match="parameter"):
        _with(**{name: value})


# -- Robot ----------------------------------------------------------------------------


@pytest.mark.requires_robot
def test_parameters_round_trip_through_the_suite() -> None:
    definition = parse_yaml(_yaml("parameters:\n  warmup: 5s"))
    suite = render_robot(definition)

    assert f"{PARAMETERS_ARGUMENT}     warmup=5s\n" in suite
    assert f"    ...    duration=${{TEST_DURATION}}\n    ...    {PARAMETERS_ARGUMENT}\n" in suite
    assert parse_robot(suite) == definition


def test_a_suite_without_parameters_renders_neither() -> None:
    assert PARAMETERS_ARGUMENT not in render_robot(parse_yaml(_yaml()))


def _suite(*, variable: str | None, argument: bool) -> str:
    suite = render_robot(parse_yaml(_yaml()))
    if variable is not None:
        suite = suite.replace("\n\n*** Test Cases ***", f"\n{variable}\n\n*** Test Cases ***")
    if argument:
        suite = suite.replace(
            "duration=${TEST_DURATION}\n",
            f"duration=${{TEST_DURATION}}\n    ...    {PARAMETERS_ARGUMENT}\n",
        )
    return suite


@pytest.mark.requires_robot
def test_a_suite_parameter_the_test_type_refuses_names_it() -> None:
    with pytest.raises(ConfigError, match=r"^&\{TEST_PARAMETERS\}: iperf2 does not accept"):
        parse_robot(_suite(variable=f"{PARAMETERS_ARGUMENT}    rate=1G", argument=True))


@pytest.mark.requires_robot
@pytest.mark.parametrize(
    ("variable", "argument", "expected"),
    [
        (f"{PARAMETERS_ARGUMENT}    warmup=5s", False, "not passed to Run Network Test"),
        (None, True, "which \\*\\*\\* Variables \\*\\*\\* doesn't set"),
        (f"{PARAMETERS_ARGUMENT}    warmup", True, "name=value"),
        (f"{PARAMETERS_ARGUMENT}    warmup=5s    warmup=1s", True, "sets 'warmup' twice"),
        ("&{OTHER}    warmup=5s", True, "unknown variable &{OTHER}"),
    ],
)
def test_a_suite_whose_parameters_would_not_take_effect_is_refused(
    variable: str | None, argument: bool, expected: str
) -> None:
    with pytest.raises(ConfigError, match=expected):
        parse_robot(_suite(variable=variable, argument=argument))


@pytest.mark.requires_robot
def test_a_suite_without_api_version_cant_set_parameters() -> None:
    # Without apiVersion a suite is v1alpha1, as 0.1 wrote it, which had no parameters:
    # refused as its labels and annotations are, naming the line that would change.
    with_parameters = _suite(variable=f"{PARAMETERS_ARGUMENT}    warmup=0s", argument=True)
    v1alpha1 = "".join(
        line
        for line in with_parameters.splitlines(keepends=True)
        if not line.startswith("Metadata")
    )
    line = v1alpha1.splitlines().index(f"{PARAMETERS_ARGUMENT}    warmup=0s") + 1

    assert "apiVersion" in with_parameters
    assert parse_robot(with_parameters).parameters == {"warmup": "0s"}
    with pytest.raises(
        ConfigError,
        match=rf"^line {line}: &\{{TEST_PARAMETERS\}} needs a suite written for "
        r"dokimi\.io/v1alpha2, which says so with `Metadata    apiVersion    "
        r"dokimi\.io/v1alpha2`\. .* no test-type parameters$",
    ):
        parse_robot(v1alpha1)


# -- what a run records and budgets ---------------------------------------------------


def test_a_disabled_warm_up_is_recorded_as_0s() -> None:
    assert type_parameters(_with(warmup="0")) == {"warmup": "0s"}


def test_the_default_warm_up_is_recorded_too() -> None:
    assert type_parameters(_with()) == {"warmup": "10s"}


def test_the_jobs_deadline_counts_the_warm_up_the_test_runs() -> None:
    default = job_deadline_seconds(_with())

    assert job_deadline_seconds(_with(warmup="70s")) == default + 60
    assert job_deadline_seconds(_with(warmup="0s")) == default - 10
