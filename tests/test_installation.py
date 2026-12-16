"""Installing dokimi on first use: the default account, in the default namespace, only.

These run against the in-memory resource client, with deploy/rbac.yaml as the
installation, so what they create is what a real first submit would create.
"""

from __future__ import annotations

import pathlib
import tomllib

import pytest
import yaml

from dokimi.k8s.installation import (
    INSTALLATION_URL,
    InstallationError,
    InstallationState,
    ensure_installed,
    installation_manifests,
)
from dokimi.k8s.resources import (
    CLUSTER_ROLE,
    KINDS,
    NAMESPACE,
    SERVICE_ACCOUNT,
)
from dokimi.service_account import ServiceAccount, ServiceAccountSource
from tests.fake_resources import FakeResources

RBAC = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "rbac.yaml"
DEFAULT = ServiceAccount("dokimi", ServiceAccountSource.DEFAULT)
RUN_NAMESPACE = "dokimi-iperf2"


def _empty_cluster() -> FakeResources:
    """A cluster dokimi has never been installed in."""
    return FakeResources(namespaces={"default", "kube-system"})


def _labels() -> list[str]:
    return [f"{doc['kind']}/{doc['metadata']['name']}" for doc in installation_manifests()]


def test_the_installation_is_deploy_rbac_yaml() -> None:
    expected = tuple(doc for doc in yaml.safe_load_all(RBAC.read_text()) if doc)

    assert installation_manifests() == expected


def test_every_kind_in_the_installation_can_be_created() -> None:
    # A kind added to the file without a client mapping would fail only on a real cluster.
    for doc in installation_manifests():
        assert (doc["apiVersion"], doc["kind"]) in KINDS, doc["kind"]


def test_the_client_has_a_create_and_a_read_for_every_kind_in_it() -> None:
    # The adapter builds method names from each kind; a wrong one fails only on a cluster.
    from kubernetes import client

    apis = {
        "core": client.CoreV1Api,
        "rbac": client.RbacAuthorizationV1Api,
    }
    for doc in installation_manifests():
        kind = KINDS[(doc["apiVersion"], doc["kind"])]
        scope = "namespaced_" if kind.namespaced else ""
        for verb in ("create", "read"):
            assert hasattr(apis[kind.api], f"{verb}_{scope}{kind.method_name}"), kind


def test_the_wheel_ships_the_file_where_the_installation_reads_it() -> None:
    # An installed CLI has no deploy/ directory: the build copies the file into the
    # package, next to the module that applies it.
    pyproject = tomllib.loads((RBAC.parent.parent / "pyproject.toml").read_text())
    included = pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]

    assert included == {"deploy/rbac.yaml": "dokimi/k8s/rbac.yaml"}


def test_the_url_in_the_fix_is_the_file_of_this_release() -> None:
    from dokimi import __version__

    assert INSTALLATION_URL.endswith(f"/v{__version__}/deploy/rbac.yaml")


def test_an_existing_account_needs_nothing() -> None:
    resources = _empty_cluster()
    resources.namespaces.add(RUN_NAMESPACE)
    resources.preexisting(SERVICE_ACCOUNT, RUN_NAMESPACE, {"metadata": {"name": "dokimi"}})

    installation = ensure_installed(resources, namespace=RUN_NAMESPACE, service_account=DEFAULT)

    assert installation.state is InstallationState.PRESENT
    assert resources.created == []


def test_a_missing_default_account_installs_everything_in_the_files_order() -> None:
    resources = _empty_cluster()

    installation = ensure_installed(resources, namespace=RUN_NAMESPACE, service_account=DEFAULT)

    assert installation.state is InstallationState.INSTALLED
    assert list(installation.created) == _labels()
    assert installation.kept == ()
    assert resources.exists(SERVICE_ACCOUNT, RUN_NAMESPACE, "dokimi")
    assert {"dokimi", RUN_NAMESPACE} <= resources.namespaces


def test_naming_dokimi_explicitly_installs_it_too() -> None:
    resources = _empty_cluster()
    named = ServiceAccount("dokimi", ServiceAccountSource.RUN_OVERRIDE)

    installation = ensure_installed(resources, namespace=RUN_NAMESPACE, service_account=named)

    assert installation.state is InstallationState.INSTALLED


def test_what_is_already_there_is_kept_as_it_is() -> None:
    # Someone adapted the ClusterRole; installing must not undo that.
    resources = _empty_cluster()
    adapted = {"metadata": {"name": "dokimi", "labels": {"adapted": "yes"}}, "rules": []}
    resources.preexisting(CLUSTER_ROLE, "", adapted)
    resources.preexisting(NAMESPACE, "", {"metadata": {"name": RUN_NAMESPACE}})

    installation = ensure_installed(resources, namespace=RUN_NAMESPACE, service_account=DEFAULT)

    assert set(installation.kept) == {"ClusterRole/dokimi", f"Namespace/{RUN_NAMESPACE}"}
    assert resources.get(CLUSTER_ROLE, "", "dokimi")["metadata"]["labels"] == {"adapted": "yes"}
    assert set(installation.created) == set(_labels()) - set(installation.kept)


def test_another_account_that_is_missing_is_refused_and_nothing_is_created() -> None:
    resources = _empty_cluster()
    other = ServiceAccount("runner", ServiceAccountSource.INSTALLATION_OVERRIDE)

    with pytest.raises(InstallationError) as raised:
        ensure_installed(resources, namespace=RUN_NAMESPACE, service_account=other)

    assert resources.created == []
    message = str(raised.value)
    assert message.startswith("cluster not ready (installation): ")
    assert "'runner' (installation-override) doesn't exist" in message
    assert "leave --service-account and DOKIMI_SERVICE_ACCOUNT unset" in message


def test_the_default_account_in_another_namespace_is_refused_and_nothing_is_created() -> None:
    # The file installs dokimi in dokimi-iperf2 only; applying it would not help.
    resources = _empty_cluster()
    resources.namespaces.add("network-tests")

    with pytest.raises(InstallationError, match="apply a copy of deploy/rbac.yaml"):
        ensure_installed(resources, namespace="network-tests", service_account=DEFAULT)

    assert resources.created == []


def test_a_refused_install_names_who_can_apply_it_and_what_was_created() -> None:
    resources = _empty_cluster()
    resources.forbidden.add("ClusterRole")

    with pytest.raises(InstallationError) as raised:
        ensure_installed(resources, namespace=RUN_NAMESPACE, service_account=DEFAULT)

    message = str(raised.value)
    assert "creating ClusterRole/dokimi was refused" in message
    assert f"kubectl apply -f {INSTALLATION_URL}" in message
    assert f"It had created Namespace/{RUN_NAMESPACE}, Namespace/dokimi" in message


def test_an_account_that_may_not_be_read_is_left_unchecked() -> None:
    # Nothing to go on: no install is attempted, and the run goes ahead as before.
    resources = _empty_cluster()
    resources.forbidden.add("ServiceAccount")

    installation = ensure_installed(resources, namespace=RUN_NAMESPACE, service_account=DEFAULT)

    assert installation.state is InstallationState.UNCHECKED
    assert resources.created == []
