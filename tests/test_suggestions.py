"""``dokimi __complete run-ids``: the run ids a completion script offers, and its limits.

Each command offers the runs it can act on, found by their labels in the namespace the
command line names; ``prometheus`` and ``cleanup`` add the runs reported under
``./results``. Whatever goes wrong, nothing is printed but what was found, and a slow
cluster costs at most the timeout.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from dokimi.cli import suggestions
from dokimi.cli.exit_codes import ExitCode
from dokimi.cli.main import main
from dokimi.k8s.identity import ownership_labels
from dokimi.k8s.ownership import PROMETHEUS_COMPONENT, owner_manifest
from dokimi.k8s.resources import CONFIG_MAP, DEPLOYMENT, JOB, Kind
from dokimi.run_identity import RunId
from tests.fake_cluster import FakeCluster
from tests.fake_resources import FakeResources

OLD = "20261020-100000-aaaaaa"
NEW = "20261022-110000-bbbbbb"
LOCAL = "20261021-090000-cccccc"
NS = "dokimi-iperf2"


def _put(store: FakeResources, kind: Kind, run_id: str, component: str, ns: str = NS) -> None:
    name = f"run-{run_id}-{component}"
    store.put(kind, ns, {"metadata": {"name": name, "labels": ownership_labels(run_id, component)}})


@pytest.fixture
def store() -> FakeResources:
    return FakeResources(namespaces={NS, "lab"})


@pytest.fixture
def results(tmp_path: Path) -> Path:
    """``./results`` with one run's reports, and folders that aren't a run's."""
    directory = tmp_path / "results"
    (directory / LOCAL).mkdir(parents=True)
    (directory / "archive").mkdir()
    (directory / "20261023-120000-dddddd.txt").touch()
    return directory


def _run_ids(command: str, store: FakeResources, results: Path, **options: Any) -> list[str]:
    seen: dict[str, Any] = {}

    def connect_to(**arguments: Any) -> FakeCluster:
        seen.update(arguments)
        return FakeCluster(resources=store, installed=False)

    found = suggestions.run_ids(command, results=results, connect_to=connect_to, **options)
    options.pop("namespace", None)
    assert seen in ({}, {"kubeconfig": None, "context": None, **options})
    return found


def test_attach_offers_the_runs_whose_job_is_there_newest_first(
    store: FakeResources, results: Path
) -> None:
    _put(store, JOB, OLD, "orchestrator")
    _put(store, JOB, NEW, "orchestrator")
    _put(store, DEPLOYMENT, "20261019-080000-eeeeee", PROMETHEUS_COMPONENT)

    assert _run_ids("attach", store, results) == [NEW, OLD]


def test_prometheus_offers_kept_prometheuses_and_the_runs_reported_locally(
    store: FakeResources, results: Path
) -> None:
    _put(store, DEPLOYMENT, OLD, PROMETHEUS_COMPONENT)
    _put(store, JOB, NEW, "orchestrator")

    assert _run_ids("prometheus", store, results) == [LOCAL, OLD]


def test_cleanup_offers_every_run_with_an_owner_or_a_prometheus(
    store: FakeResources, results: Path
) -> None:
    store.put(CONFIG_MAP, NS, owner_manifest(RunId(NEW), NS))
    _put(store, DEPLOYMENT, OLD, PROMETHEUS_COMPONENT)
    _put(store, DEPLOYMENT, OLD, "other")

    assert _run_ids("cleanup", store, results) == [NEW, LOCAL, OLD]


def test_the_namespace_and_cluster_come_from_the_command_line(
    store: FakeResources, results: Path
) -> None:
    _put(store, JOB, OLD, "orchestrator")
    _put(store, JOB, NEW, "orchestrator", ns="lab")

    assert _run_ids(
        "attach", store, results, namespace="lab", kubeconfig="/k/config", context="lab-fra-1"
    ) == [NEW]


def test_objects_without_dokimis_labels_are_not_runs(store: FakeResources, results: Path) -> None:
    labels = ownership_labels(OLD, "orchestrator")
    store.put(
        JOB,
        NS,
        {
            "metadata": {
                "name": "foreign",
                "labels": {**labels, "app.kubernetes.io/managed-by": "helm"},
            }
        },
    )
    store.put(JOB, NS, {"metadata": {"name": "odd", "labels": {**labels, "dokimi.io/run-id": "x"}}})

    assert _run_ids("attach", store, results) == []


def test_a_command_that_takes_no_run_id_gets_nothing(store: FakeResources, results: Path) -> None:
    _put(store, JOB, OLD, "orchestrator")

    assert _run_ids("submit", store, results) == []


def test_no_cluster_still_offers_the_local_runs(results: Path) -> None:
    def unreachable(**_: Any) -> FakeCluster:
        raise OSError("connection refused")

    assert suggestions.run_ids("cleanup", results=results, connect_to=unreachable) == [LOCAL]


def test_a_slow_cluster_costs_at_most_the_timeout(results: Path) -> None:
    released = threading.Event()

    def hanging(**_: Any) -> FakeCluster:
        released.wait(10)
        raise AssertionError("waited for")

    try:
        found = suggestions.run_ids("cleanup", results=results, connect_to=hanging, timeout=0.05)
    finally:
        released.set()

    assert found == [LOCAL]


def test_a_missing_results_directory_is_no_error(store: FakeResources, tmp_path: Path) -> None:
    _put(store, DEPLOYMENT, OLD, PROMETHEUS_COMPONENT)

    assert _run_ids("cleanup", store, tmp_path / "absent") == [OLD]


def test_every_command_with_a_source_takes_a_run_id() -> None:
    from dokimi.cli import completion
    from dokimi.cli.main import build_parser

    taking = {
        command.name
        for command in completion.commands(build_parser())
        if any(argument.values is completion.Values.RUN_ID for argument in command.arguments)
    }

    assert taking == set(suggestions.RUN_ID_SOURCES)


def test_the_hidden_command_prints_one_id_per_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked: dict[str, Any] = {}

    def run_ids(command: str, **options: Any) -> list[str]:
        asked.update(options, command=command)
        return [NEW, OLD]

    monkeypatch.setattr(suggestions, "run_ids", run_ids)

    code = main(["__complete", "run-ids", "cleanup", "-n", "lab", "--context", "lab-fra-1"])

    assert code == ExitCode.PASS
    assert capsys.readouterr().out == f"{NEW}\n{OLD}\n"
    assert asked == {
        "command": "cleanup",
        "namespace": "lab",
        "kubeconfig": None,
        "context": "lab-fra-1",
    }
