<!--
The description is the record: see CONTRIBUTING.md, "Pull requests". For a planned work
item, start the title with its id, for example "M1-08: managed Prometheus provisioning".
-->

## What changed

<!-- What changed, what was decided, and why. -->

## Not done, and why

<!-- What was deliberately left out, so nobody mistakes it for an oversight. And what is
left as follow-up, and where it will be done. -->

## Acceptance criteria

<!-- For a work item: each criterion, met or not. Delete this section otherwise. -->

## Checklist

- [ ] Tests come with the change, and `uv run ruff check .`, `uv run ruff format --check .`,
      `uv run mypy` and `uv run pytest` pass locally
- [ ] The documentation changed with the behaviour: the README, `docs/`, and the table in
      `tests/README.md` for a new test file
- [ ] `CHANGELOG.md` has the change's line under *Unreleased*, or no user can see the change
- [ ] Tried on the test environment, naming the profile, or said here why not
- [ ] Targets `dev`, unless it is a release or a fix cherry-picked to `main`
- [ ] **dokimi.io:** the website needs no change, or a pull request in
      [dokimi-website](https://github.com/dokimi-io/dokimi-website) against the same branch is
      linked here
- [ ] AI assistance, if any, is named here and in the commits' `Co-Authored-By:` trailers
- [ ] A separate comment, *What the reviewer should specifically check*, follows this one
