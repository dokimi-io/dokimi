"""A run's footprint: what it found in the cluster, what it added, and what it left.

Part of ``diagnostics.json`` (M2-11). Three moments, three sources:

* **Found**, at the start of phase 4, before the run deploys anything: the supporting
  exporters and the Prometheus the cluster already runs, and everything an earlier run left
  in the run's namespace, such as a node-exporter or a kept Prometheus. Each entry says
  whether this run used it.
* **Added**, as the run deploys it: every object the Job creates goes through
  :class:`RecordingResources`, which writes it down. The test pods are created by the Robot
  processes, outside the Job's own client, so phase 10's listing adds what it finds of this
  run's that wasn't recorded.
* **Left**, once phase 11 has cleaned up: this run's objects still in the namespace. So a
  run that kept its evidence lists exactly what it kept.

What is listed is what the Job's service account may list (``deploy/rbac.yaml``):
ConfigMaps, Pods, Services and DaemonSets. What it can't list is known from its creation
and its deletion through :class:`RecordingResources`: the managed Prometheus's
Deployment, which a run never deletes, is left, and the run-start lock's Lease, which the
claim releases, is not.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from dokimi.k8s.identity import COMPONENT_LABEL, MANAGED_BY, MANAGED_BY_LABEL, RUN_ID_LABEL
from dokimi.k8s.ownership import (
    ORCHESTRATOR_COMPONENT,
    TEST_ID_LABEL,
    is_run_owned,
    run_selector,
)
from dokimi.k8s.resources import (
    CONFIG_MAP,
    DAEMON_SET,
    POD,
    SERVICE,
    Kind,
    Manifest,
    ResourceClient,
)
from dokimi.run_identity import RunId

__all__ = [
    "LISTED_KINDS",
    "Footprint",
    "FoundInCluster",
    "RecordingResources",
    "RunObject",
    "owned_by",
]

#: The kinds of run-owned objects the Job may list, and so can see without having created
#: them.
LISTED_KINDS: tuple[Kind, ...] = (CONFIG_MAP, POD, SERVICE, DAEMON_SET)


@dataclass(frozen=True, slots=True)
class RunObject:
    """One object a run owns: this run's, or an earlier one's."""

    kind: str
    namespace: str
    name: str
    run_id: str
    component: str = ""
    test_id: str = ""
    #: For something found: whether this run used it, as a run reuses a node-exporter.
    used: bool = False
    #: The object that controls it, ``<kind>/<name>``, such as a node-exporter pod's
    #: DaemonSet: it goes with that one. ``""`` if none does.
    controller: str = ""

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.kind, self.namespace, self.name)


@dataclass(frozen=True, slots=True)
class FoundInCluster:
    """Something the cluster runs of its own, found by its Service: not dokimi's."""

    kind: str
    namespace: str
    service: str
    #: Whether this run used it: its Prometheus scrapes a supporting exporter, and an
    #: existing Prometheus is not used yet, since ``auto`` falls back to ``managed``.
    used: bool


@dataclass(slots=True)
class Footprint:
    """What the run found, added and left. ``None`` where it wasn't looked at."""

    #: The cluster's own, ``None`` until phase 4 has looked.
    in_cluster: list[FoundInCluster] | None = None
    #: What earlier runs left in the namespace, ``None`` until phase 4 has looked.
    earlier_runs: list[RunObject] | None = None
    #: What this run created, in the order it did.
    added: list[RunObject] = field(default_factory=list)
    #: This run's objects after cleanup, ``None`` until phase 11 has looked.
    left: list[RunObject] | None = None
    #: Why *left* is ``None`` after phase 11, if it is.
    left_unknown: str = ""
    #: What the run itself deleted, by kind, namespace and name: never left.
    deleted: set[tuple[str, str, str]] = field(default_factory=set)

    def add(self, entries: Iterable[RunObject]) -> None:
        """Add what is not in *added* yet, keeping the order it was first seen in."""
        known = {entry.key for entry in self.added}
        for entry in entries:
            if entry.key not in known:
                known.add(entry.key)
                self.added.append(entry)

    def mark_used(self, kind: str, name: str) -> None:
        """Mark what an earlier run left, of *kind* named *name*, as used by this run."""
        if self.earlier_runs is None:
            return
        self.earlier_runs = [
            RunObject(**{**asdict(entry), "used": True})
            if (entry.kind, entry.name) == (kind, name)
            else entry
            for entry in self.earlier_runs
        ]

    def record_left(self, listed: Sequence[RunObject]) -> None:
        """*left*: what is listed now, and what was added that can't be listed.

        Of what can't be listed, what the run deleted itself is not left, such as the
        run-start lock's Lease, which the claim takes and releases.
        """
        listable = {kind.kind for kind in LISTED_KINDS}
        unlisted = [
            entry
            for entry in self.added
            if entry.kind not in listable and entry.key not in self.deleted
        ]
        # A pod whose controller the run deleted is going with it, though the garbage
        # collector may not have marked it yet: the node-exporter's, right after cleanup.
        going = {f"{kind}/{name}" for kind, namespace, name in self.deleted}
        staying = [entry for entry in listed if entry.controller not in going]
        self.left = sorted([*staying, *unlisted], key=lambda entry: entry.key)

    def to_document(self) -> dict[str, Any]:
        def rows(entries: Sequence[Any] | None) -> list[dict[str, Any]] | None:
            return None if entries is None else [asdict(entry) for entry in entries]

        return {
            "found": {"in_cluster": rows(self.in_cluster), "earlier_runs": rows(self.earlier_runs)},
            "added": rows(self.added),
            "left": rows(self.left),
            "left_unknown": self.left_unknown,
        }

    def summary(self) -> list[str]:
        """The Job log's lines."""
        lines = []
        if self.in_cluster is not None:
            own = ", ".join(
                f"{item.kind} ({item.namespace}/{item.service}{', used' if item.used else ''})"
                for item in self.in_cluster
            )
            lines.append(f"  found in the cluster: {own or 'nothing of its own'}")
        if self.earlier_runs is not None:
            by_run: dict[str, int] = {}
            for entry in self.earlier_runs:
                by_run[entry.run_id] = by_run.get(entry.run_id, 0) + 1
            earlier = ", ".join(f"{count} of run {run}" for run, count in sorted(by_run.items()))
            lines.append(f"  found from earlier runs: {earlier or 'nothing'}")
        lines.append(f"  added: {len(self.added)} object(s)")
        if self.left is not None:
            lines.append(f"  left: {', '.join(_name(entry) for entry in self.left) or 'nothing'}")
        elif self.left_unknown:
            lines.append(f"  left: unknown ({self.left_unknown})")
        return lines


def _name(entry: RunObject) -> str:
    return f"{entry.kind}/{entry.name}"


def owned_by(
    resources: ResourceClient, namespace: str, run_id: RunId | None = None
) -> list[RunObject]:
    """The run-owned objects in *namespace* the Job may list: *run_id*'s, or every run's.

    As :func:`~dokimi.k8s.ownership.find_run_owned` finds them, without the orchestrator,
    and with each one's controller. One already being deleted is left out: it is on its
    way, not left.
    """
    found: list[RunObject] = []
    for kind in LISTED_KINDS:
        for item in resources.list(kind, run_selector(run_id), namespace):
            metadata = item.get("metadata") or {}
            labels = metadata.get("labels") or {}
            if (
                not is_run_owned(item, run_id)
                or labels.get(COMPONENT_LABEL) == ORCHESTRATOR_COMPONENT
                or metadata.get("deletionTimestamp")
            ):
                continue
            controller = next(
                (
                    f"{reference.get('kind')}/{reference.get('name')}"
                    for reference in metadata.get("ownerReferences") or ()
                    if reference.get("controller")
                ),
                "",
            )
            found.append(
                RunObject(
                    kind=kind.kind,
                    namespace=metadata.get("namespace", namespace),
                    name=metadata["name"],
                    run_id=labels[RUN_ID_LABEL],
                    component=labels.get(COMPONENT_LABEL, ""),
                    test_id=labels.get(TEST_ID_LABEL, ""),
                    controller=controller,
                )
            )
    return sorted(found, key=lambda entry: entry.key)


class RecordingResources:
    """A :class:`ResourceClient` that writes down every object it creates for *run_id*.

    It writes down what it deletes too, so that what the run removed itself, such as the
    run-start lock's Lease, is never counted as left. Everything else is passed through
    as it is. An object not labelled as this run's is not part of its footprint.
    """

    def __init__(self, inner: ResourceClient, run_id: RunId, footprint: Footprint) -> None:
        self._inner = inner
        self._run_id = str(run_id)
        self.footprint = footprint

    def create(self, kind: Kind, namespace: str, body: Manifest) -> Manifest:
        created = self._inner.create(kind, namespace, body)
        labels = (created.get("metadata") or {}).get("labels") or {}
        if labels.get(MANAGED_BY_LABEL) == MANAGED_BY and labels.get(RUN_ID_LABEL) == self._run_id:
            self.footprint.add(
                [
                    RunObject(
                        kind=kind.kind,
                        namespace=namespace,
                        name=created["metadata"]["name"],
                        run_id=self._run_id,
                        component=labels.get(COMPONENT_LABEL, ""),
                        test_id=labels.get(TEST_ID_LABEL, ""),
                    )
                ]
            )
        return created

    def get(self, kind: Kind, namespace: str, name: str) -> Manifest:
        return self._inner.get(kind, namespace, name)

    def list(self, kind: Kind, label_selector: str, namespace: str | None = None) -> list[Manifest]:
        return self._inner.list(kind, label_selector, namespace)

    def replace(self, kind: Kind, namespace: str, body: Manifest) -> Manifest:
        return self._inner.replace(kind, namespace, body)

    def delete(
        self,
        kind: Kind,
        namespace: str,
        name: str,
        *,
        uid: str,
        resource_version: str | None = None,
    ) -> None:
        self._inner.delete(kind, namespace, name, uid=uid, resource_version=resource_version)
        self.footprint.deleted.add((kind.kind, namespace, name))
