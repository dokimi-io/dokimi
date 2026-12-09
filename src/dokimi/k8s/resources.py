"""The narrow slice of the Kubernetes API that run ownership needs.

This is the generic, per-kind counterpart of :mod:`dokimi.k8s.cluster`. That
module is the CLI's view of a cluster — submit, find, stream, list nodes; this one is what
creating, finding and deleting arbitrary run-owned objects needs. Both raise the same
:class:`~dokimi.k8s.cluster.ClusterError`, so a failure here reaches the CLI's
exit-code mapping unchanged.

Ownership, exclusivity and scoped deletion are written against :class:`ResourceClient`
rather than against the official client directly. That keeps the safety rules testable
without a cluster — the tests drive them against an in-memory fake with the same
conflict semantics — and keeps the official client's untyped, per-kind method sprawl in
one adapter, :class:`KubernetesResources`.

Objects cross this boundary as plain manifest dictionaries in the API's own camelCase
shape, the same shape a YAML manifest has.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from dokimi.k8s.cluster import ClusterError

__all__ = [
    "CLUSTER_ROLE",
    "CLUSTER_ROLE_BINDING",
    "CONFIG_MAP",
    "REQUEST_TIMEOUT_SECONDS",
    "DAEMON_SET",
    "DEPLOYMENT",
    "JOB",
    "KINDS",
    "LEASE",
    "NAMESPACE",
    "POD",
    "ROLE",
    "ROLE_BINDING",
    "SERVICE",
    "SERVICE_ACCOUNT",
    "STATEFUL_SET",
    "AlreadyExistsError",
    "ClusterError",
    "ConflictError",
    "ForbiddenError",
    "Kind",
    "KubernetesResources",
    "Manifest",
    "NotFoundError",
    "ResourceClient",
    "bounded_api_client",
]

Manifest = dict[str, Any]

#: How long any one call to the API server may take. Every phase of a run is bounded, and
#: a call that hangs would hold that bound open, or a pooled connection cleanup then waits
#: on. A timed-out call is a :class:`ClusterError` like any other failed one.
REQUEST_TIMEOUT_SECONDS = 30.0


def bounded_api_client() -> Any:
    """An API client for the loaded credentials, whose calls stay within their timeout.

    urllib3 retries a read that timed out three times by default, which would make a call
    that hangs take four timeouts. A connection that fails is still retried: that is quick,
    and usually a blip.
    """
    from kubernetes import client
    from urllib3.util.retry import Retry

    configuration = client.Configuration.get_default_copy()
    configuration.retries = Retry(total=3, read=0)
    return client.ApiClient(configuration)


@dataclass(frozen=True)
class Kind:
    """A resource kind, and where the official client keeps its methods.

    Most kinds are namespaced. A cluster-scoped one, such as a Namespace or a ClusterRole,
    has no namespace: :class:`ResourceClient` takes ``""`` for it, and ignores it.
    """

    api_version: str
    kind: str
    #: The snake_case infix in the official client's method names, e.g. ``config_map``.
    method_name: str
    #: Which of the adapter's API groups serves it.
    api: str
    namespaced: bool = True

    def __str__(self) -> str:
        return self.kind


CONFIG_MAP = Kind("v1", "ConfigMap", "config_map", "core")
POD = Kind("v1", "Pod", "pod", "core")
SERVICE = Kind("v1", "Service", "service", "core")
SERVICE_ACCOUNT = Kind("v1", "ServiceAccount", "service_account", "core")
JOB = Kind("batch/v1", "Job", "job", "batch")
DEPLOYMENT = Kind("apps/v1", "Deployment", "deployment", "apps")
DAEMON_SET = Kind("apps/v1", "DaemonSet", "daemon_set", "apps")
STATEFUL_SET = Kind("apps/v1", "StatefulSet", "stateful_set", "apps")
LEASE = Kind("coordination.k8s.io/v1", "Lease", "lease", "coordination")
ROLE = Kind("rbac.authorization.k8s.io/v1", "Role", "role", "rbac")
ROLE_BINDING = Kind("rbac.authorization.k8s.io/v1", "RoleBinding", "role_binding", "rbac")
NAMESPACE = Kind("v1", "Namespace", "namespace", "core", namespaced=False)
CLUSTER_ROLE = Kind(
    "rbac.authorization.k8s.io/v1", "ClusterRole", "cluster_role", "rbac", namespaced=False
)
CLUSTER_ROLE_BINDING = Kind(
    "rbac.authorization.k8s.io/v1",
    "ClusterRoleBinding",
    "cluster_role_binding",
    "rbac",
    namespaced=False,
)

#: Every kind above, by its manifest's ``apiVersion`` and ``kind``: how a manifest read from
#: a file finds the client methods that create it.
KINDS: dict[tuple[str, str], Kind] = {
    (each.api_version, each.kind): each
    for each in (
        CONFIG_MAP,
        POD,
        SERVICE,
        SERVICE_ACCOUNT,
        JOB,
        DEPLOYMENT,
        DAEMON_SET,
        STATEFUL_SET,
        LEASE,
        ROLE,
        ROLE_BINDING,
        NAMESPACE,
        CLUSTER_ROLE,
        CLUSTER_ROLE_BINDING,
    )
}


class AlreadyExistsError(ClusterError):
    """``create`` found an object of that kind and name already there (HTTP 409)."""


class ConflictError(ClusterError):
    """An optimistic-concurrency precondition failed (HTTP 409 on replace or delete)."""


class NotFoundError(ClusterError):
    """The object does not exist (HTTP 404)."""


class ForbiddenError(ClusterError):
    """The credentials in use may not do this (HTTP 403)."""


class ResourceClient(Protocol):
    """What ownership, exclusivity and cleanup need from a cluster, and nothing more."""

    def create(self, kind: Kind, namespace: str, body: Manifest) -> Manifest:
        """Create *body*; raise :class:`AlreadyExistsError` if the name is taken."""
        ...

    def get(self, kind: Kind, namespace: str, name: str) -> Manifest:
        """Read one object; raise :class:`NotFoundError` if it is absent."""
        ...

    def list(self, kind: Kind, label_selector: str, namespace: str | None = None) -> list[Manifest]:
        """List objects matching *label_selector*, in *namespace* or, if ``None``, everywhere."""
        ...

    def replace(self, kind: Kind, namespace: str, body: Manifest) -> Manifest:
        """Replace an object; *body* carries ``metadata.resourceVersion``.

        Raises :class:`ConflictError` if the object changed since that version was read.
        """
        ...

    def delete(
        self,
        kind: Kind,
        namespace: str,
        name: str,
        *,
        uid: str,
        resource_version: str | None = None,
    ) -> None:
        """Delete one object, only if it is still the object with *uid*.

        The uid precondition is what stops a delete from hitting a same-named object
        created after the one that was selected. *resource_version*, if given, also
        requires it to be unmodified since it was read. Raises :class:`NotFoundError` if
        it is already gone, :class:`ConflictError` if a precondition failed.
        """
        ...


class KubernetesResources:
    """:class:`ResourceClient` over the official ``kubernetes`` client."""

    def __init__(self, api_client: Any | None = None) -> None:
        from kubernetes import client

        self._api_client = api_client if api_client is not None else client.ApiClient()
        self._apis: dict[str, Any] = {
            "core": client.CoreV1Api(self._api_client),
            "apps": client.AppsV1Api(self._api_client),
            "batch": client.BatchV1Api(self._api_client),
            "coordination": client.CoordinationV1Api(self._api_client),
            "rbac": client.RbacAuthorizationV1Api(self._api_client),
        }

    @classmethod
    def from_environment(cls) -> KubernetesResources:
        """In-cluster credentials inside the Job, the local kubeconfig anywhere else."""
        from kubernetes import config

        try:
            config.load_incluster_config()
        except config.ConfigException:
            try:
                config.load_kube_config()
            except (config.ConfigException, FileNotFoundError) as error:
                raise ClusterError(
                    f"no usable cluster credentials: {error}. Set KUBECONFIG, or run "
                    "inside the cluster."
                ) from error
        return cls(bounded_api_client())

    def create(self, kind: Kind, namespace: str, body: Manifest) -> Manifest:
        if not kind.namespaced:
            method = self._method(kind, f"create_{kind.method_name}")
            return self._call(method, body=body, on_conflict=AlreadyExistsError)
        method = self._method(kind, f"create_namespaced_{kind.method_name}")
        return self._call(method, namespace=namespace, body=body, on_conflict=AlreadyExistsError)

    def get(self, kind: Kind, namespace: str, name: str) -> Manifest:
        if not kind.namespaced:
            return self._call(self._method(kind, f"read_{kind.method_name}"), name=name)
        method = self._method(kind, f"read_namespaced_{kind.method_name}")
        return self._call(method, name=name, namespace=namespace)

    def list(self, kind: Kind, label_selector: str, namespace: str | None = None) -> list[Manifest]:
        if namespace is None:
            method = self._method(kind, f"list_{kind.method_name}_for_all_namespaces")
            result = self._call(method, label_selector=label_selector)
        else:
            method = self._method(kind, f"list_namespaced_{kind.method_name}")
            result = self._call(method, namespace=namespace, label_selector=label_selector)
        items: list[Manifest] = result.get("items") or []
        return items

    def replace(self, kind: Kind, namespace: str, body: Manifest) -> Manifest:
        method = self._method(kind, f"replace_namespaced_{kind.method_name}")
        return self._call(method, name=body["metadata"]["name"], namespace=namespace, body=body)

    def delete(
        self,
        kind: Kind,
        namespace: str,
        name: str,
        *,
        uid: str,
        resource_version: str | None = None,
    ) -> None:
        from kubernetes import client

        method = self._method(kind, f"delete_namespaced_{kind.method_name}")
        options = client.V1DeleteOptions(
            preconditions=client.V1Preconditions(uid=uid, resource_version=resource_version),
            propagation_policy="Background",
        )
        self._call(method, name=name, namespace=namespace, body=options)

    def _method(self, kind: Kind, name: str) -> Any:
        return getattr(self._apis[kind.api], name)

    def _call(
        self,
        method: Any,
        *,
        on_conflict: type[ClusterError] = ConflictError,
        **kwargs: Any,
    ) -> Manifest:
        from kubernetes.client.exceptions import ApiException
        from urllib3.exceptions import HTTPError as TransportError

        try:
            result = method(**kwargs, _request_timeout=REQUEST_TIMEOUT_SECONDS)
        except TransportError as error:
            # Not an ApiException, and easy to miss: untranslated, it escapes as a
            # traceback that Python exits 1 with, `fail` in the exit-code table.
            raise ClusterError(
                f"lost contact with the Kubernetes API server ({type(error).__name__}: {error})"
            ) from error
        except ApiException as error:
            if error.status == 404:
                raise NotFoundError(error.reason) from error
            if error.status == 409:
                raise on_conflict(error.reason) from error
            if error.status == 403:
                raise ForbiddenError(f"HTTP 403: {error.reason}") from error
            raise ClusterError(f"HTTP {error.status}: {error.reason}") from error
        serialized: Manifest = self._api_client.sanitize_for_serialization(result) or {}
        return serialized
