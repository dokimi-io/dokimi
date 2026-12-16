"""The service account a run's Job runs as, and where that choice came from.

The Job does what a run does in the cluster: it lists nodes, claims the run-start lock and
creates the test pods. So it needs grants, and it gets them from the service account it
runs as. These rules decide which one that is, and this module is where they become code:

* **Two override levels and a default**, the same levels every image has:
  ``--service-account`` for one run, ``DOKIMI_SERVICE_ACCOUNT`` for one installation, and
  ``dokimi`` otherwise, the account ``deploy/rbac.yaml`` creates. The documented setup
  needs no flag, and a cluster with an account of its own sets it once.
* **Resolved on the submitter's side.** The name goes into the Job's ``serviceAccountName``;
  nothing inside the Job reads it.
* **Where it came from is kept**, so ``--dry-run`` can show it, the way it shows each
  image's source.
* **A name Kubernetes would refuse is refused here**, before anything is created.

Whether the account exists, and installing it when it is the default and doesn't, is
:mod:`dokimi.k8s.installation`'s.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from dokimi.model import ConfigError

__all__ = [
    "DEFAULT_SERVICE_ACCOUNT",
    "SERVICE_ACCOUNT_ENV_VAR",
    "ServiceAccount",
    "ServiceAccountSource",
    "resolve_service_account",
]

#: The account ``deploy/rbac.yaml`` creates, with exactly the grants a run needs.
DEFAULT_SERVICE_ACCOUNT = "dokimi"

#: The installation level on the submitter's side.
SERVICE_ACCOUNT_ENV_VAR = "DOKIMI_SERVICE_ACCOUNT"

# A DNS subdomain (RFC 1123): what Kubernetes requires of a service account's name.
_DNS_SUBDOMAIN = re.compile(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*")
_MAX_LENGTH = 253


class ServiceAccountSource(StrEnum):
    """Which level chose the service account, as ``--dry-run`` shows it."""

    RUN_OVERRIDE = "run-override"
    INSTALLATION_OVERRIDE = "installation-override"
    DEFAULT = "default"


@dataclass(frozen=True, slots=True)
class ServiceAccount:
    """A resolved service account name, and where it came from."""

    name: str
    source: ServiceAccountSource

    @property
    def is_default(self) -> bool:
        """Whether this is the account ``deploy/rbac.yaml`` creates, however it was chosen.

        Naming ``dokimi`` explicitly asks for the same account as not naming one, so it
        counts too: what matters is which account the Job runs as, not who said so.
        """
        return self.name == DEFAULT_SERVICE_ACCOUNT


def resolve_service_account(
    flag: str | None = None, *, env: Mapping[str, str] | None = None
) -> ServiceAccount:
    """The run's service account: ``--service-account`` over ``DOKIMI_SERVICE_ACCOUNT``
    over ``dokimi``.

    An empty or blank value counts as not given, as it does for ``DOKIMI_CLUSTER``: a
    variable set to nothing in a CI file means "no override", not "no account".

    Raises:
        ConfigError: if the name given is not one Kubernetes accepts. Before anything is
            created.
    """
    given = (flag or "").strip()
    if given:
        return ServiceAccount(
            _validated(given, "--service-account"), ServiceAccountSource.RUN_OVERRIDE
        )
    environment = os.environ if env is None else env
    installation = (environment.get(SERVICE_ACCOUNT_ENV_VAR) or "").strip()
    if installation:
        return ServiceAccount(
            _validated(installation, SERVICE_ACCOUNT_ENV_VAR),
            ServiceAccountSource.INSTALLATION_OVERRIDE,
        )
    return ServiceAccount(DEFAULT_SERVICE_ACCOUNT, ServiceAccountSource.DEFAULT)


def _validated(name: str, where: str) -> str:
    if len(name) > _MAX_LENGTH or not _DNS_SUBDOMAIN.fullmatch(name):
        raise ConfigError(
            f"{where} {name!r} is not a service account name: use lowercase letters, digits, "
            f"'-' and '.', starting and ending with a letter or digit, at most {_MAX_LENGTH} "
            "characters"
        )
    return name
