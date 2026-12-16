"""Test type plugins.

Each test type declares its images, parameters, pod specs, capabilities for a given
parameter set and environment, ``start()``, ``is_complete()`` and its exporter. The
interface is :class:`~dokimi.testtypes.interface.TestTypePlugin`; :func:`plugin_for` is
how the rest of the library gets from a definition's :class:`~dokimi.model.TestType` to
the code that runs it, and :func:`parameters_for` is how a definition becomes that
plugin's parameters.

A definition sets a test type's parameters in two places. The ones every test type has,
:data:`FIELD_PARAMETERS`, are fields of ``spec.test`` of their own. Everything else the
test type accepts, such as ``iperf2``'s ``warmup``, goes under ``spec.test.parameters``,
and :func:`check_parameters` checks it against the test type's own list.
"""

from __future__ import annotations

from collections.abc import Iterable

from dokimi.model import ConfigError, Duration, TestDefinition, TestType
from dokimi.testtypes.interface import TestParameters, TestTypePlugin, WorkloadImage
from dokimi.testtypes.iperf2 import Iperf2

__all__ = [
    "FIELD_PARAMETERS",
    "refuse_fields_as_parameters",
    "check_parameters",
    "parameters_for",
    "plugin_for",
    "type_parameters",
    "warmup_seconds_for",
]

#: Parameters a definition sets as fields of ``spec.test`` of their own, under the same
#: name the test type's schema gives them.
FIELD_PARAMETERS: tuple[str, ...] = ("protocol", "targetBandwidth", "duration")


def plugin_for(test_type: TestType, *, image: WorkloadImage | str | None = None) -> TestTypePlugin:
    """The plugin for *test_type*. *image* replaces its release-default image."""
    match test_type:
        case TestType.IPERF2:
            return Iperf2(image=image)


def parameters_for(definition: TestDefinition) -> dict[str, str]:
    """*definition*'s test parameters, spelled as its plugin's schema accepts them.

    The fields of ``spec.test`` and what ``spec.test.parameters`` sets. A parameter set in
    neither takes the schema's default, as ``iperf2``'s warm-up does: on unless disabled.
    """
    return {
        **definition.parameters,
        "protocol": definition.protocol.value,
        "targetBandwidth": str(definition.target_bandwidth),
        "duration": str(definition.duration),
    }


def refuse_fields_as_parameters(test_type: str, names: Iterable[str]) -> None:
    """Refuse, naming *test_type*, any of *names* that is a field of ``spec.test`` of its own.

    Raises:
        ConfigError: for ``protocol``, ``targetBandwidth`` or ``duration`` among *names*.
    """
    as_fields = sorted(set(names) & set(FIELD_PARAMETERS))
    if as_fields:
        raise ConfigError(
            f"{test_type} takes {', '.join(repr(name) for name in as_fields)} as a field of "
            "the test, not as a parameter: " + ", ".join(f"spec.test.{name}" for name in as_fields)
        )


def check_parameters(definition: TestDefinition) -> TestParameters:
    """*definition*'s parameters, checked by its test type: what a run would run with.

    Raises:
        ConfigError: naming the test type, for a parameter it doesn't accept, one set
            under ``parameters`` that is a field of ``spec.test`` of its own, or a value
            it refuses.
    """
    test_type = definition.test_type.value
    schema = plugin_for(definition.test_type).parameter_schema()
    refuse_fields_as_parameters(test_type, definition.parameters)
    accepted = [name for name in schema.names if name not in FIELD_PARAMETERS]
    unknown = sorted(set(definition.parameters) - set(accepted))
    if unknown:
        raise ConfigError(
            f"{test_type} does not accept the parameter(s) {', '.join(unknown)}. "
            + (
                f"Accepted parameters are: {', '.join(accepted)}"
                if accepted
                else f"{test_type} accepts none"
            )
        )
    return schema.validate(parameters_for(definition))


def type_parameters(definition: TestDefinition) -> dict[str, str]:
    """Every parameter of *definition*'s test type that isn't a field of ``spec.test``.

    As the run runs them, defaults included, in their canonical spelling: what a run's
    result files record, so that a warm-up disabled with ``0s`` reads as ``0s``.
    """
    written = check_parameters(definition).written
    return {name: text for name, text in written.items() if name not in FIELD_PARAMETERS}


def warmup_seconds_for(definition: TestDefinition) -> float:
    """The discarded warm-up pass *definition*'s workload runs before measuring, in seconds.

    ``0`` when it is disabled. A test type added later decides its own here: the
    ``match`` names each one. The Job's deadline is computed from it at submission.
    """
    params = check_parameters(definition)
    match definition.test_type:
        case TestType.IPERF2:
            return float(params.get("warmup", Duration).seconds)
