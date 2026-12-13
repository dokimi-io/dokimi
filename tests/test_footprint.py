"""A run's footprint, without a run: recording, listing, and what counts as left (M2-11).

The run itself, found and added and left through ``dokimi execute``, is in ``test_cli.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from dokimi.diagnostics import capture
from dokimi.diagnostics.footprint import (
    Footprint,
    FoundInCluster,
    RecordingResources,
    RunObject,
    owned_by,
)
from dokimi.execution.artifacts import RunArtifacts
from dokimi.k8s.ownership import ownership_labels
from dokimi.k8s.resources import CONFIG_MAP, DAEMON_SET, POD
from dokimi.planning import Plan, PlannedPair
from dokimi.planning.nodes import node_facts
from dokimi.run_identity import RunId
from tests.fake_cluster import node
from tests.fake_resources import FakeResources

RUN = RunId("20261208-100000-abcdef")
EARLIER = RunId("20261201-100000-fedcba")
NAMESPACE = "dokimi-iperf2"
PLAN = Plan(
    waves=(
        (PlannedPair("pair-001", node_facts(node("worker-01")), node_facts(node("worker-02"))),),
    )
)


def _manifest(name: str, run_id: RunId, **labels: Any) -> dict[str, Any]:
    return {
        "metadata": {
            "name": name,
            "namespace": NAMESPACE,
            "labels": ownership_labels(run_id, **labels),
        }
    }


def test_what_the_run_creates_is_recorded_in_order() -> None:
    footprint = Footprint()
    resources = RecordingResources(FakeResources(), RUN, footprint)

    resources.create(DAEMON_SET, NAMESPACE, _manifest("ne", RUN, component="node-exporter"))
    resources.create(
        POD, NAMESPACE, _manifest("client", RUN, test_id="pair-001", component="client")
    )

    assert footprint.added == [
        RunObject("DaemonSet", NAMESPACE, "ne", str(RUN), "node-exporter"),
        RunObject("Pod", NAMESPACE, "client", str(RUN), "client", "pair-001"),
    ]


def test_what_is_not_the_runs_is_not_its_footprint() -> None:
    footprint = Footprint()
    resources = RecordingResources(FakeResources(), RUN, footprint)

    resources.create(CONFIG_MAP, NAMESPACE, _manifest("other", EARLIER))
    resources.create(CONFIG_MAP, NAMESPACE, {"metadata": {"name": "plain", "namespace": NAMESPACE}})

    assert footprint.added == []
    # Passed through all the same.
    assert resources.get(CONFIG_MAP, NAMESPACE, "plain")["metadata"]["name"] == "plain"


def test_listing_finds_one_runs_objects_or_every_runs_and_not_what_is_going() -> None:
    fake = FakeResources()
    fake.put(POD, NAMESPACE, _manifest("mine", RUN, component="client"))
    fake.put(DAEMON_SET, NAMESPACE, _manifest("theirs", EARLIER, component="node-exporter"))
    going = _manifest("going", RUN, component="server")
    going["metadata"]["deletionTimestamp"] = "2026-12-08T10:00:00Z"
    fake.put(POD, NAMESPACE, going)

    assert [entry.name for entry in owned_by(fake, NAMESPACE, RUN)] == ["mine"]
    assert {entry.name for entry in owned_by(fake, NAMESPACE)} == {"mine", "theirs"}


def test_a_deployment_the_job_cannot_list_is_left_as_it_was_added() -> None:
    footprint = Footprint()
    footprint.add([RunObject("Deployment", NAMESPACE, "prom", str(RUN), "prometheus")])
    footprint.add([RunObject("Pod", NAMESPACE, "client", str(RUN), "client")])

    footprint.record_left([RunObject("Service", NAMESPACE, "prom", str(RUN), "prometheus")])

    assert [(entry.kind, entry.name) for entry in footprint.left or []] == [
        ("Deployment", "prom"),
        ("Service", "prom"),
    ]


def test_something_found_is_marked_used_by_kind_and_name() -> None:
    footprint = Footprint(
        earlier_runs=[
            RunObject("DaemonSet", NAMESPACE, "ne", str(EARLIER), "node-exporter"),
            RunObject("ConfigMap", NAMESPACE, "ne", str(EARLIER)),
        ]
    )

    footprint.mark_used("DaemonSet", "ne")

    assert [entry.used for entry in footprint.earlier_runs or []] == [True, False]


def test_the_document_says_what_was_not_looked_at() -> None:
    document = Footprint().to_document()

    assert document == {
        "found": {"in_cluster": None, "earlier_runs": None},
        "added": [],
        "left": None,
        "left_unknown": "",
    }


def test_the_summary_names_what_was_found_and_left() -> None:
    footprint = Footprint(
        in_cluster=[FoundInCluster("kube-state-metrics", "monitoring", "ksm", True)],
        earlier_runs=[RunObject("DaemonSet", NAMESPACE, "ne", str(EARLIER))],
    )
    footprint.record_left([RunObject("Pod", NAMESPACE, "client", str(RUN))])

    assert footprint.summary() == [
        "  found in the cluster: kube-state-metrics (monitoring/ksm, used)",
        f"  found from earlier runs: 1 of run {EARLIER}",
        "  added: 0 object(s)",
        "  left: Pod/client",
    ]


def test_the_snapshot_adds_the_runs_objects_it_did_not_create_itself(tmp_path: Path) -> None:
    # The test pods: a Robot process created them, with a client of its own.
    fake = FakeResources()
    fake.put(POD, NAMESPACE, _manifest("client", RUN, test_id="pair-001", component="client"))
    recorded = Footprint()
    recorded.add([RunObject("Deployment", NAMESPACE, "prom", str(RUN), "prometheus")])

    diagnostics = capture(
        fake,
        run_id=RUN,
        namespace=NAMESPACE,
        plan=PLAN,
        started=(),
        artifacts=RunArtifacts(tmp_path, str(RUN)),
        list_nodes=lambda: [],
        footprint=recorded,
    )

    assert diagnostics.complete
    assert diagnostics.footprint is not None
    assert [entry.name for entry in diagnostics.footprint.added] == ["prom", "client"]
    # The report holds a copy: the run's own record is unchanged.
    assert [entry.name for entry in recorded.added] == ["prom"]
    added = json.loads(diagnostics.to_json())["footprint"]["added"]
    assert [entry["kind"] for entry in added] == ["Deployment", "Pod"]


def test_without_a_footprint_the_snapshot_lists_nothing_more(tmp_path: Path) -> None:
    diagnostics = capture(
        FakeResources(),
        run_id=RUN,
        namespace=NAMESPACE,
        plan=PLAN,
        started=(),
        artifacts=RunArtifacts(tmp_path, str(RUN)),
        list_nodes=lambda: [],
    )

    assert diagnostics.footprint is None
    assert json.loads(diagnostics.to_json())["footprint"] is None


def test_what_the_run_deleted_itself_is_not_left() -> None:
    # The run-start lock: a Lease the claim takes and releases, which the Job can't list.
    from dokimi.k8s.resources import LEASE  # noqa: PLC0415

    footprint = Footprint()
    fake = FakeResources()
    resources = RecordingResources(fake, RUN, footprint)
    lock = _manifest("dokimi-run-lock", RUN, component="run-lock")
    lock["metadata"]["namespace"] = "dokimi"
    created = resources.create(LEASE, "dokimi", lock)
    resources.delete(LEASE, "dokimi", "dokimi-run-lock", uid=created["metadata"]["uid"])

    footprint.record_left([])

    assert [entry.kind for entry in footprint.added] == ["Lease"]
    assert footprint.left == []


def test_a_pod_whose_controller_the_run_deleted_is_not_left() -> None:
    # Right after cleanup the node-exporter's pods are still listed: the garbage collector
    # hasn't marked them yet. They go with their DaemonSet, which the run deleted.
    fake = FakeResources()
    footprint = Footprint()
    resources = RecordingResources(fake, RUN, footprint)
    daemon_set = resources.create(
        DAEMON_SET, NAMESPACE, _manifest("ne", RUN, component="node-exporter")
    )
    pod = _manifest("ne-x2k", RUN, component="node-exporter")
    pod["metadata"]["ownerReferences"] = [{"kind": "DaemonSet", "name": "ne", "controller": True}]
    fake.put(POD, NAMESPACE, pod)
    kept = _manifest("prom-7d9", RUN, component="prometheus")
    kept["metadata"]["ownerReferences"] = [
        {"kind": "ReplicaSet", "name": "prom", "controller": True}
    ]
    fake.put(POD, NAMESPACE, kept)
    resources.delete(DAEMON_SET, NAMESPACE, "ne", uid=daemon_set["metadata"]["uid"])

    listed = owned_by(fake, NAMESPACE, RUN)
    footprint.record_left(listed)

    assert {entry.name: entry.controller for entry in listed} == {
        "ne-x2k": "DaemonSet/ne",
        "prom-7d9": "ReplicaSet/prom",
    }
    assert [entry.name for entry in footprint.left or []] == ["prom-7d9"]
