# syntax=docker/dockerfile:1

# The iperf2 test-workload image: both the client and the server role.
#
# Slim Alpine, the project's base for test workloads: iperf2 is a C program with no
# glibc dependency, and Alpine keeps a shell and busybox's nc and netstat, which the
# client's start trigger and both readiness probes use. The exporter ships in
# this image too, so the parser always matches the tool version it parses. It is Python,
# standard library only, so that it can be tested with the rest of the code.
#
# The base is pinned by digest, because a tag is a pointer someone else can move. iperf is
# pinned to its exact version and revision, because its output format is what the exporter
# parses, and the exporter is written against one version: a change there is a reviewed
# pull request. python3 is pinned only to its minor version (`~3.14`). The exporter and
# the scripts use its standard library only, and Alpine keeps just the newest revision of
# a package per branch, so an exact pin broke every build each time Alpine shipped a
# Python fix (#66, #81, #67). What a release ships stays reproducible from its digest,
# and its SBOM lists every package it resolved.
#
# The weekly `iperf2 pins` workflow builds this without a cache, so a pin that no longer
# resolves opens an issue on that schedule, not in a contributor's pull request.

ARG ALPINE_VERSION=3.24.2
ARG ALPINE_DIGEST=sha256:294b683cb724975bec92580e1e685676bd4b50bda910ddb8c51d4cabeaec77e6

FROM alpine:${ALPINE_VERSION}@${ALPINE_DIGEST}

ARG IPERF_VERSION=2.2.1-r0
ARG PYTHON_VERSION=3.14

LABEL org.opencontainers.image.source="https://github.com/dokimi-io/dokimi" \
      org.opencontainers.image.description="dokimi: iperf2 test workload and its exporter" \
      org.opencontainers.image.licenses="MIT"

RUN apk add --no-cache "iperf=${IPERF_VERSION}" "python3~${PYTHON_VERSION}"

COPY --chmod=0755 images/iperf2/dokimi-iperf2-client.sh /usr/local/bin/dokimi-iperf2-client
COPY --chmod=0755 images/iperf2/dokimi-iperf2-server.sh /usr/local/bin/dokimi-iperf2-server
COPY --chmod=0755 images/iperf2/dokimi_iperf2_exporter.py /usr/local/bin/dokimi-iperf2-exporter

# The pods' root filesystem is read-only: nothing to cache bytecode into, and no need to.
ENV PYTHONDONTWRITEBYTECODE=1

# Non-root. Pod network only in Milestone-01, so nothing here
# needs a privileged port, raw sockets or host networking. The same uid as the
# orchestrator image, and the pod spec states it too.
USER 65532:65532
WORKDIR /tmp
