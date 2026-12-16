# syntax=docker/dockerfile:1

# The orchestrator's own image: the one-shot in-cluster Job a run submits.
#
# Base is `python:3.14-slim`, deliberately not the Alpine base used for
# test-workload images: the Python ecosystem's wheels are predominantly built against
# glibc, and musl means packages compiled from source or missing wheels entirely.
#
# Everything is installed from the repository-root `uv.lock` with `uv sync --locked`,
# which fails rather than re-resolving if the lockfile does not match `pyproject.toml`.
# The same lockfile builds the CLI distribution, so the two cannot drift apart.

# Both are the project's version floors. PYTHON_VERSION tracks `requires-python` in
# pyproject.toml, and UV_VERSION is the release fixing GHSA-2cv4-cqwr-gwf7, which
# `[tool.uv] required-version` enforces — an older uv here fails the build rather than
# silently installing with a vulnerable installer.
ARG PYTHON_VERSION=3.14
ARG UV_VERSION=0.12.18

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM python:${PYTHON_VERSION}-slim AS build

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/orchestrator

WORKDIR /src

# Dependencies first, from the lockfile alone, so editing source does not re-resolve or
# re-download anything.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --extra robot --no-install-project

# The `robot` extra above is not a contradiction of the core's no-Robot rule. The core
# library must stay importable without Robot Framework, and CI proves it does; but phase
# 6 of a run executes the rendered suite through Robot's own runner inside this Job,
# so this image is one of the places Robot genuinely is a runtime
# dependency. The CLI distribution installs without it.

COPY README.md LICENSE ./
COPY src ./src
# Part of the package: the build copies it in, as pyproject.toml's force-include says, and
# fails without it.
COPY deploy/rbac.yaml ./deploy/rbac.yaml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --extra robot --no-editable


FROM python:${PYTHON_VERSION}-slim AS runtime

LABEL org.opencontainers.image.source="https://github.com/dokimi-io/dokimi" \
      org.opencontainers.image.description="dokimi: one-shot in-cluster orchestrator Job" \
      org.opencontainers.image.licenses="MIT"

# Non-root, as every image this project publishes must be. The orchestrator
# talks to the API server and reads exporter endpoints; it has no reason to be root, and
# host networking, which only a test workload may ever be allowed, is not for this.
RUN groupadd --gid 65532 orchestrator \
 && useradd --uid 65532 --gid 65532 --no-create-home --shell /usr/sbin/nologin orchestrator

COPY --from=build --chown=root:root /opt/orchestrator /opt/orchestrator

# Phase 6 runs the rendered suite through Robot Framework, and the suite
# imports the resource file and the library adapter from here. They are not part of the
# installed package, deliberately: they are the Robot-facing surface, and the library
# never imports them.
COPY --chown=root:root robot/resources /opt/dokimi/robot/resources
COPY --chown=root:root robot/libraries /opt/dokimi/robot/libraries

# Robot writes `output.xml` per pair and `rebot` merges them (phase 9a), so
# the Job needs somewhere writable that is not the read-only application directory.
RUN install -d -o 65532 -g 65532 /work

ENV PATH="/opt/orchestrator/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    DOKIMI_ROBOT_DIR=/opt/dokimi/robot

USER 65532:65532
WORKDIR /work

ENTRYPOINT ["dokimi"]
