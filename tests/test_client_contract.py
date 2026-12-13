"""Every adapter call, through the real client library, against an API server that hangs up.

The other adapter tests replace the client's APIs with stand-ins, so they never run the
client's own argument checks. That is where kubernetes 37 broke dokimi (#84): it refuses
``_request_timeout=(30, None)`` before it opens a connection, with a pydantic
``ValidationError`` that no ``except`` here expects. 37 checks request bodies against its
models too. Against a server that closes every connection, each call the client accepts
loses contact, and the adapters turn that into :class:`ClusterError`; a call the client
refuses fails with something else, and this test with it. The ``kubernetes-majors`` and
``beyond-the-cap`` jobs run it against every major they install.
"""

from __future__ import annotations

import socket
import threading
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from kubernetes import client
from urllib3.util.retry import Retry

from dokimi.k8s._kubernetes import KubernetesCluster
from dokimi.k8s.cluster import ClusterError
from dokimi.k8s.ownership import RUN_OWNED_KINDS
from dokimi.k8s.resources import LEASE, Kind, KubernetesResources

LOST = "lost contact with the Kubernetes API server"

_CONTAINERS = {"containers": [{"name": "c", "image": "i"}], "restartPolicy": "Never"}
_TEMPLATE = {"metadata": {"labels": {"a": "b"}}, "spec": _CONTAINERS}
_WORKLOAD = {"selector": {"matchLabels": {"a": "b"}}, "template": _TEMPLATE}

#: The smallest body each kind's model accepts: what a real manifest always has.
SPECS: dict[str, dict[str, Any]] = {
    "Pod": _CONTAINERS,
    "Job": {"template": _TEMPLATE},
    "Deployment": _WORKLOAD,
    "DaemonSet": _WORKLOAD,
    "StatefulSet": _WORKLOAD,
}


@pytest.fixture(scope="module")
def hanging_up() -> Iterator[str]:
    """A server that accepts each connection and closes it unanswered.

    Not a closed port: Windows retries a refused connection for about two seconds, which
    would make this test take minutes there.
    """
    server = socket.create_server(("127.0.0.1", 0))

    def serve() -> None:
        while True:
            try:
                connection, _ = server.accept()
            except OSError:
                return  # closed: the test is over
            connection.close()

    threading.Thread(target=serve, daemon=True).start()
    yield f"http://127.0.0.1:{server.getsockname()[1]}"
    server.close()


def _api_client(host: str) -> Any:
    configuration = client.Configuration()
    configuration.host = host
    configuration.retries = Retry(total=0)
    return client.ApiClient(configuration)


@pytest.fixture
def cluster(hanging_up: str) -> KubernetesCluster:
    return KubernetesCluster(_api_client(hanging_up))


@pytest.fixture
def resources(hanging_up: str) -> KubernetesResources:
    return KubernetesResources(_api_client(hanging_up))


def _manifest(kind: str, api_version: str = "v1") -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "apiVersion": api_version,
        "kind": kind,
        "metadata": {"name": "a", "namespace": "ns"},
    }
    if kind in SPECS:
        manifest["spec"] = SPECS[kind]
    return manifest


CLUSTER_CALLS: dict[str, Callable[[KubernetesCluster], object]] = {
    "create ConfigMap": lambda c: c.create(_manifest("ConfigMap")),
    "create Job": lambda c: c.create(_manifest("Job", "batch/v1")),
    "find_job": lambda c: c.find_job("ns", "a=b"),
    "find_pod": lambda c: c.find_pod("ns", "a=b"),
    "read_pod": lambda c: c.read_pod("ns", "pod"),
    "list_nodes": lambda c: c.list_nodes(),
    "stream_logs": lambda c: list(c.stream_logs("ns", "pod", "orchestrator")),
}


@pytest.mark.parametrize("call", CLUSTER_CALLS.values(), ids=CLUSTER_CALLS.keys())
def test_the_client_accepts_every_call_the_cluster_adapter_makes(
    cluster: KubernetesCluster, call: Callable[[KubernetesCluster], object]
) -> None:
    with pytest.raises(ClusterError, match=LOST):
        call(cluster)


def test_the_client_accepts_the_port_forward_question(cluster: KubernetesCluster) -> None:
    # Unanswered, the question leaves it to the forwards; refused by the client, it would raise.
    assert cluster.may_port_forward("ns") is None


@pytest.mark.parametrize("kind", [*RUN_OWNED_KINDS, LEASE], ids=str)
def test_the_client_accepts_every_call_the_resource_adapter_makes(
    resources: KubernetesResources, kind: Kind
) -> None:
    body = _manifest(kind.kind, kind.api_version)
    calls: list[Callable[[], object]] = [
        lambda: resources.create(kind, "ns", body),
        lambda: resources.get(kind, "ns", "a"),
        lambda: resources.list(kind, "a=b", namespace="ns"),
        lambda: resources.list(kind, "a=b"),
        lambda: resources.replace(kind, "ns", body),
        lambda: resources.delete(kind, "ns", "a", uid="u", resource_version="1"),
    ]
    for call in calls:
        with pytest.raises(ClusterError, match=LOST):
            call()
