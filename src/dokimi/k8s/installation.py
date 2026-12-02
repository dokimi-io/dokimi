"""What a cluster needs once before any run, and installing it on first use.

``deploy/rbac.yaml`` is that installation: dokimi's two namespaces, the ``dokimi`` service
account the Job runs as, the ``dokimi-prometheus`` account, and their grants. Before a run
is submitted, the CLI checks that the run's service account exists in the run's
namespace. Then:

* **It exists:** nothing to do. The file's objects are created together, so the account
  stands for the rest.
* **It doesn't, and it is the default account in the namespace the file puts it in:** the
  CLI applies the file with the submitter's own credentials. It creates what is missing and
  leaves what is there as it is, so an installation someone adapted is never changed. This
  takes the right to create namespaces and RBAC objects, which a cluster administrator has
  and a restricted submitter may not; a refusal says who can apply the file instead.
* **It doesn't, and it is another account or another namespace:** the file can't help, since
  it installs ``dokimi`` in ``dokimi-iperf2`` only. The run is refused before anything is
  created, and the message says what to create.

If the submitter may not even read service accounts, the check can't tell, and the run is
submitted as before: the Job's own calls then say what is missing.

The file ships inside the package, so an installed CLI applies the version it was
released with. In a source checkout the package is ``src/dokimi`` and the file is read
from ``deploy/``, where it lives.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from importlib import resources as package_files
from importlib.resources.abc import Traversable
from pathlib import Path

import yaml

from dokimi import __version__
from dokimi.k8s.resources import (
    KINDS,
    SERVICE_ACCOUNT,
    AlreadyExistsError,
    ForbiddenError,
    Manifest,
    NotFoundError,
    ResourceClient,
)
from dokimi.service_account import DEFAULT_SERVICE_ACCOUNT, ServiceAccount

__all__ = [
    "INSTALLATION_URL",
    "Installation",
    "InstallationError",
    "InstallationState",
    "ensure_installed",
    "installation_manifests",
]

_FILE = "rbac.yaml"

#: Where an administrator gets the file this CLI applies, for messages that name the fix.
INSTALLATION_URL = (
    f"https://raw.githubusercontent.com/dokimi-io/dokimi/v{__version__}/deploy/{_FILE}"
)


class InstallationError(RuntimeError):
    """The run's service account is missing and could not be installed: exit ``4``.

    Spelled like a failed preflight check, ``cluster not ready (<reason>)``, because it is
    one: the cluster isn't ready for a run, and nothing was submitted.
    """

    reason = "installation"

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(f"cluster not ready ({self.reason}): {detail}")


class InstallationState(StrEnum):
    """What :func:`ensure_installed` found, and did."""

    #: The run's service account exists. Nothing was created.
    PRESENT = "present"
    #: It was missing, and the CLI applied the installation.
    INSTALLED = "installed"
    #: The submitter may not read service accounts, so nobody knows. Nothing was created.
    UNCHECKED = "unchecked"


@dataclass(frozen=True, slots=True)
class Installation:
    """The outcome of :func:`ensure_installed`, for the CLI to report."""

    state: InstallationState
    #: ``Kind/name`` of each object the CLI created, in the order it did.
    created: tuple[str, ...] = field(default=())
    #: ``Kind/name`` of each object that was already there and was left as it is.
    kept: tuple[str, ...] = field(default=())


def ensure_installed(
    resources: ResourceClient,
    *,
    namespace: str,
    service_account: ServiceAccount,
    manifests: Callable[[], Sequence[Manifest]] | None = None,
) -> Installation:
    """Make sure *service_account* exists in *namespace*, installing it if it is ours.

    *manifests* is the installation to apply: the packaged file unless a test gives
    another.

    Raises:
        InstallationError: if the account is missing and can't be installed: it isn't the
            default one in the default namespace, or creating it was refused.
    """
    try:
        resources.get(SERVICE_ACCOUNT, namespace, service_account.name)
        return Installation(InstallationState.PRESENT)
    except ForbiddenError:
        return Installation(InstallationState.UNCHECKED)
    except NotFoundError:
        pass

    installation = (manifests or installation_manifests)()
    installs_in = _account_namespace(installation)
    if not service_account.is_default or namespace != installs_in:
        raise InstallationError(_missing(service_account, namespace, installs_in))
    return _apply(resources, installation)


def installation_manifests() -> tuple[Manifest, ...]:
    """The objects ``deploy/rbac.yaml`` creates, in the order it lists them."""
    documents = yaml.safe_load_all(_installation_file().read_text(encoding="utf-8"))
    return tuple(document for document in documents if document)


def _installation_file() -> Traversable:
    packaged = package_files.files(__package__) / _FILE
    if packaged.is_file():
        return packaged
    # A source checkout, where the package is src/dokimi and the build hasn't copied the
    # file in: read it where it lives.
    return Path(__file__).resolve().parents[3] / "deploy" / _FILE


def _account_namespace(installation: Sequence[Manifest]) -> str:
    """The namespace the installation creates the default service account in."""
    namespaces: list[str] = [
        manifest["metadata"]["namespace"]
        for manifest in installation
        if (manifest["kind"], manifest["metadata"]["name"])
        == (SERVICE_ACCOUNT.kind, DEFAULT_SERVICE_ACCOUNT)
    ]
    (namespace,) = namespaces
    return namespace


def _apply(resources: ResourceClient, installation: Sequence[Manifest]) -> Installation:
    """Create every object that is missing, in order. Namespaces come first in the file."""
    created: list[str] = []
    kept: list[str] = []
    for manifest in installation:
        kind = KINDS[(manifest["apiVersion"], manifest["kind"])]
        metadata = manifest["metadata"]
        label = f"{kind}/{metadata['name']}"
        try:
            resources.create(kind, metadata.get("namespace", ""), manifest)
        except AlreadyExistsError:
            kept.append(label)
            continue
        except ForbiddenError as error:
            raise InstallationError(_refused(label, created)) from error
        created.append(label)
    return Installation(InstallationState.INSTALLED, tuple(created), tuple(kept))


def _missing(service_account: ServiceAccount, namespace: str, installs_in: str) -> str:
    where = f"service account {service_account.name!r} ({service_account.source})"
    if service_account.is_default:
        return (
            f"{where} doesn't exist in namespace {namespace!r}. dokimi installs it on first "
            f"use in {installs_in!r} only. For {namespace!r}, apply a copy of "
            f"deploy/{_FILE} with its namespace changed, or name an account that exists "
            "there with --service-account or DOKIMI_SERVICE_ACCOUNT"
        )
    return (
        f"{where} doesn't exist in namespace {namespace!r}. Create it there, with the grants "
        f"deploy/{_FILE} gives {DEFAULT_SERVICE_ACCOUNT!r}, or leave --service-account and "
        f"DOKIMI_SERVICE_ACCOUNT unset to use {DEFAULT_SERVICE_ACCOUNT!r}, which dokimi "
        f"installs on first use in {installs_in!r}"
    )


def _refused(label: str, created: Sequence[str]) -> str:
    done = f" It had created {', '.join(created)}." if created else ""
    return (
        f"dokimi isn't installed in this cluster yet, and creating {label} was refused: "
        f"installing takes the right to create namespaces and RBAC objects.{done} Ask a "
        f"cluster administrator to apply it once: kubectl apply -f {INSTALLATION_URL}"
    )
