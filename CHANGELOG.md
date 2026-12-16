# Changelog

What each release brings. Versions follow semantic versioning; before 1.0, a minor version may
still change an interface, and its entry here says so.

## Unreleased

**Changed**

- **A run's Job runs as the service account `dokimi` by default.** `--service-account` is no
  longer needed in the documented setup. `DOKIMI_SERVICE_ACCOUNT` chooses another account for
  an installation, and `--service-account` still chooses one for a single run; `submit
  --dry-run` shows which one is used, and where that came from. This changes a default: a run
  that passed no flag used to run as its namespace's `default` account.
- **The first `submit` or `preflight` installs `deploy/rbac.yaml`** when the `dokimi` account
  is missing from `dokimi-iperf2`, with your own credentials. It creates only what is missing
  and changes nothing that is there. If your credentials may not create RBAC objects, it stops
  before creating anything of the run, exits `4` (`cluster not ready (installation)`) and
  names the file an administrator applies.
- **A missing service account of your own is refused before anything is created,** with exit
  `4`, rather than a Job whose pod never starts. dokimi only installs `dokimi`.
- `submit` and `preflight` now read the run's service account first, which takes `get` on
  ServiceAccounts in the run's namespace. Without it, they warn and submit as before.
- **The `iperf2` image takes Alpine's newest `python3` 3.14 revision** rather than an exact
  one, which Alpine drops when it ships the next. `iperf` stays pinned exactly, since its
  output is what the exporter parses. A release's image is still fixed by its digest, and
  its SBOM lists the packages it resolved.
- **Test definitions are versioned: `apiVersion: dokimi.io/v1alpha2`, with everything to test
  under `spec`.** dokimi still reads 0.1's definitions, `dokimi.io/v1alpha1`, and runs them
  exactly as before; `dokimi convert --to yaml` prints one in the new version. A `.robot`
  suite says its version as `Metadata    apiVersion    dokimi.io/v1alpha2`, and one without
  it is read as 0.1's. `dokimi --version` shows the format's version on a line of its own.
- **A YAML definition is checked against a published JSON Schema,** and every problem names
  its field, such as `spec.test.duraton`, all of them at once.
- **A key written twice in a YAML definition is an error** that names the key and both lines,
  instead of the last one silently winning. A date stays the text it was written as.

**Added**

- **A test type's own parameters in the definition, under `spec.test.parameters`:**
  `iperf2`'s warm-up pass, `warmup: 5s`, or `warmup: 0s` to disable it. In a `.robot` suite
  they are `&{TEST_PARAMETERS}    warmup=5s`, passed to `Run Network Test`, in a suite that
  says `Metadata    apiVersion    dokimi.io/v1alpha2`, as labels need it too. A parameter the
  test type doesn't accept, or a value it refuses, is a configuration error naming the test
  type. The result files' new `parameters` column records what each test ran with, defaults
  included, and the Job's deadline counts the warm-up the test runs.

- **`metadata.labels` and `metadata.annotations`,** in YAML and, as `Metadata    label:<key>`
  and `Metadata    annotation:<key>`, in Robot. They change nothing a run does, and are kept
  with its results: in `tests.csv` and `tests.jsonl`, as two new last columns, and in
  `run.json`.
- **A YAML file may hold several definitions,** one per document. `validate` checks them all,
  and `convert` converts them all, to a file each with the new `--output-directory`. `submit`
  and `preflight` run one definition and refuse a file with several.
- **`diagnostics.json` says what a run found, added and left** in its new `footprint`: what
  the cluster already ran and what earlier runs left behind, each marked as used or not,
  everything the run created, and, written once cleanup is done, what it left. So a run that
  kept its evidence lists exactly what it kept.
- dokimi depends on `jsonschema`.

## 0.1.0 — 2026-11-25

The first release: one network performance test, from the definition you write to a verdict CI
can act on.

**Writing and running a test**

- A test definition in YAML or as a Robot Framework suite, strict about both: anything dokimi
  doesn't understand is refused, saying where and why. `dokimi validate` checks one without a
  cluster, and `dokimi convert` prints it in the other format.
- One directed `iperf2` test, UDP or TCP, between two nodes you name, over the pod network, with
  a warm-up pass before the measured one.
- `dokimi submit` runs it as a one-shot Kubernetes Job and streams its log. `--dry-run` renders
  the plan and the manifests and creates nothing. `dokimi attach` picks a run up again, from any
  machine.
- One run at a time per cluster: a run claims the cluster before it measures, because two runs
  would compete for the network they measure.
- A preflight before any test: the nodes, scheduling, image pull, pod-to-pod connectivity and
  DNS, with the test's own pods. `dokimi preflight` runs only that.

**Measuring, and the verdict**

- A Prometheus of the run's own, with a node-exporter when the cluster has none. It is kept
  after the run, and `dokimi prometheus <run-id>` opens it on a local port.
- The result is read directly from each test pod's exporter, the receiver's view for UDP, and
  checked against what Prometheus holds.
- Pass criteria with their units, such as `Throughput Should Be At Least 400 megabits per
  second`, evaluated for each pair: pass, fail, or error when a pair couldn't be measured. No
  data is never a pass.
- The exit code is the verdict: `0` pass, `1` fail, `2` error. `3` is a configuration error,
  `4` a cluster that isn't ready, `5` an internal error.

**Reports and cleanup**

- Robot Framework's log and report, and the result files: one record per test and one per
  criterion, as CSV and JSONL, and the run's own record, `run.json`. They come back to your
  machine with the run's log.
- A snapshot of where every pod ran and how it ended, taken while that evidence exists.
- A run removes what it deployed. One that didn't pass keeps its evidence for you to look at,
  without holding the cluster, until `dokimi cleanup` removes it. `--retain` chooses
  otherwise.
- Tab completion for bash, zsh and fish: `dokimi completion <shell>`.

**Installing**

- On PyPI as `dokimi-io`: `uv tool install --python 3.14 'dokimi-io[robot]'` gives the `dokimi`
  command, with Robot Framework for `.robot` tests. Without `[robot]`, it reads tests written in
  YAML. The release also carries the wheel.

**Images**

- The orchestrator and `iperf2` images, for amd64 and arm64, signed, and pinned by digest in the
  released CLI, so a run uses the images it was released with.

**Not in 0.1:** tests across many nodes at once, other test types, latency, and a result
database. The [roadmap](https://dokimi.io/roadmap/) shows what comes next.
