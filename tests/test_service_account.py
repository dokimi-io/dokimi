"""Which service account a run's Job runs as: the flag, the variable, or ``dokimi``."""

from __future__ import annotations

import pytest

from dokimi.model import ConfigError
from dokimi.service_account import (
    DEFAULT_SERVICE_ACCOUNT,
    SERVICE_ACCOUNT_ENV_VAR,
    ServiceAccount,
    ServiceAccountSource,
    resolve_service_account,
)


def test_without_a_flag_or_a_variable_the_run_uses_dokimi() -> None:
    account = resolve_service_account(None, env={})

    assert account == ServiceAccount("dokimi", ServiceAccountSource.DEFAULT)


def test_the_variable_overrides_the_default() -> None:
    account = resolve_service_account(None, env={SERVICE_ACCOUNT_ENV_VAR: "runner"})

    assert account == ServiceAccount("runner", ServiceAccountSource.INSTALLATION_OVERRIDE)


def test_the_flag_overrides_the_variable() -> None:
    account = resolve_service_account("ci", env={SERVICE_ACCOUNT_ENV_VAR: "runner"})

    assert account == ServiceAccount("ci", ServiceAccountSource.RUN_OVERRIDE)


@pytest.mark.parametrize("blank", ["", "   ", "\n"])
def test_a_blank_value_counts_as_not_given(blank: str) -> None:
    # A variable set to nothing in a CI file means "no override", not "no account".
    account = resolve_service_account(blank, env={SERVICE_ACCOUNT_ENV_VAR: blank})

    assert account.source is ServiceAccountSource.DEFAULT


def test_surrounding_whitespace_is_trimmed() -> None:
    assert resolve_service_account(" runner\n", env={}).name == "runner"


@pytest.mark.parametrize(
    "name", ["Runner", "run_ner", "-runner", "runner-", "run ner", "a" * 254, "runner."]
)
def test_a_name_kubernetes_would_refuse_is_a_configuration_error(name: str) -> None:
    with pytest.raises(ConfigError, match="--service-account"):
        resolve_service_account(name, env={})


def test_the_variable_is_named_when_its_value_is_refused() -> None:
    with pytest.raises(ConfigError, match=SERVICE_ACCOUNT_ENV_VAR):
        resolve_service_account(None, env={SERVICE_ACCOUNT_ENV_VAR: "Runner"})


@pytest.mark.parametrize("name", ["runner", "ci.runner", "a" * 253, "0"])
def test_a_dns_subdomain_is_accepted(name: str) -> None:
    assert resolve_service_account(name, env={}).name == name


@pytest.mark.parametrize(
    ("account", "is_default"),
    [
        (ServiceAccount(DEFAULT_SERVICE_ACCOUNT, ServiceAccountSource.DEFAULT), True),
        # Naming dokimi asks for the same account as naming none.
        (ServiceAccount(DEFAULT_SERVICE_ACCOUNT, ServiceAccountSource.RUN_OVERRIDE), True),
        (ServiceAccount("runner", ServiceAccountSource.INSTALLATION_OVERRIDE), False),
    ],
)
def test_the_default_account_is_dokimi_however_it_was_chosen(
    account: ServiceAccount, is_default: bool
) -> None:
    assert account.is_default is is_default
