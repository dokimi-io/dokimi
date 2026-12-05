"""Values a completion script asks for while you press tab: ``dokimi __complete``.

Most of what shell completion offers is in the scripts themselves
(:mod:`dokimi.cli.completion`): commands, flags, fixed values, files, kubeconfig contexts
and cluster names, all without starting Python. Run ids are the exception. The ones worth
offering are in the cluster, so the scripts run this hidden command for them, and for
nothing else. Its rules:

* **Bounded.** It answers within :data:`TIMEOUT_SECONDS`, with whatever it has by then.
  A tab press must never hang on a slow or unreachable API server.
* **Silent.** Anything that goes wrong, no cluster, no credentials, no permission to list,
  leaves out what it would have found, and nothing more. The scripts also discard its
  stderr.
* **Read-only, with your own credentials:** it lists objects carrying a run's labels in
  the run's namespace, as ``dokimi cleanup --dry-run`` would, and touches nothing.

Which objects stand for a run depends on what the command does with it, so each command
names its own source in :data:`RUN_ID_SOURCES`. A command that takes a run id and has no
entry there gets no suggestions.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from dokimi.k8s.cluster import ClusterClient, connect
from dokimi.k8s.identity import (
    COMPONENT_LABEL,
    MANAGED_BY,
    MANAGED_BY_LABEL,
    RUN_ID_LABEL,
    validate_run_id,
)
from dokimi.k8s.namespaces import namespace_for
from dokimi.k8s.ownership import PROMETHEUS_COMPONENT
from dokimi.k8s.resources import CONFIG_MAP, DEPLOYMENT, JOB, Kind
from dokimi.model import DEFAULT_RESULTS_DIRECTORY, ConfigError, TestType

__all__ = ["KINDS", "RUN_ID_SOURCES", "TIMEOUT_SECONDS", "RunIdSource", "run_ids"]

#: How long a tab press may wait for the cluster, Python's start-up not included.
TIMEOUT_SECONDS = 1.0

#: What ``dokimi __complete`` can be asked for.
KINDS = ("run-ids",)


@dataclass(frozen=True, slots=True)
class RunIdSource:
    """Where the run ids one command can act on are found."""

    #: The kinds in the run's namespace whose objects stand for a run.
    kinds: tuple[Kind, ...]
    #: Only objects of this component, such as a kept Prometheus; ``None`` for any.
    component: str | None = None
    #: Also the runs whose reports are under ``./results``, each in a folder named after it.
    local: bool = False


#: By command. ``attach`` follows a run whose Job is still there; ``prometheus`` opens a
#: kept Prometheus; ``cleanup`` removes whatever a run left, its owner or its Prometheus.
#: The last two also offer the runs you have reports of: the folders are named after them.
RUN_ID_SOURCES: Mapping[str, RunIdSource] = {
    "attach": RunIdSource(kinds=(JOB,)),
    "prometheus": RunIdSource(kinds=(DEPLOYMENT,), component=PROMETHEUS_COMPONENT, local=True),
    "cleanup": RunIdSource(kinds=(CONFIG_MAP, DEPLOYMENT), local=True),
}


def run_ids(
    command: str,
    *,
    namespace: str | None = None,
    kubeconfig: str | None = None,
    context: str | None = None,
    results: Path = Path(DEFAULT_RESULTS_DIRECTORY),
    connect_to: Callable[..., ClusterClient] | None = None,
    timeout: float = TIMEOUT_SECONDS,
) -> list[str]:
    """The run ids *command* can act on, newest first. Never raises.

    *namespace*, *kubeconfig* and *context* are what the command line being completed says
    so far, so the suggestions come from the cluster that command would go to.
    """
    source = RUN_ID_SOURCES.get(command)
    if source is None:
        return []
    found = set(_local(results)) if source.local else set()

    def from_cluster() -> set[str]:
        cluster = (connect_to or connect)(kubeconfig=kubeconfig, context=context)
        return _in_cluster(cluster, source, namespace_for(TestType.IPERF2.value, namespace))

    found |= _within(timeout, from_cluster)
    # A run id starts with when the run started, so this puts the newest first.
    return sorted(found, reverse=True)


def _local(results: Path) -> Iterable[str]:
    """The folders under *results* that are named like a run."""
    try:
        folders = [path.name for path in results.iterdir() if path.is_dir()]
    except OSError:
        return []
    return [name for name in folders if _is_run_id(name)]


def _in_cluster(cluster: ClusterClient, source: RunIdSource, namespace: str) -> set[str]:
    selector = f"{MANAGED_BY_LABEL}={MANAGED_BY},{RUN_ID_LABEL}"
    if source.component is not None:
        selector += f",{COMPONENT_LABEL}={source.component}"
    resources = cluster.resources()
    labels = (
        (manifest.get("metadata", {}).get("labels") or {}).get(RUN_ID_LABEL, "")
        for kind in source.kinds
        for manifest in resources.list(kind, selector, namespace=namespace)
    )
    return {run_id for run_id in labels if _is_run_id(run_id)}


def _within(timeout: float, find: Callable[[], set[str]]) -> set[str]:
    """What *find* returns within *timeout*; nothing if it takes longer or fails.

    It runs on a daemon thread, so one still waiting on the API server when the answer is
    due is abandoned, and doesn't keep the process from exiting.
    """
    found: list[set[str]] = []

    def run() -> None:
        # Silent by design: a tab press shows no errors.
        with contextlib.suppress(Exception):
            found.append(find())

    worker = threading.Thread(target=run, name="dokimi-complete", daemon=True)
    worker.start()
    worker.join(timeout)
    return found[0] if found else set()


def _is_run_id(name: str) -> bool:
    try:
        validate_run_id(name)
    except ConfigError:
        return False
    return True
