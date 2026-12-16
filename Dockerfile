# syntax=docker/dockerfile:1
# Targets:  cli (default)  |  lambda (AWS Lambda container image)
# Architecture-aware: the builder stage detects the machine (uname -m) so the same Dockerfile builds on Apple Silicon (aarch64)
# and on x86_64 CI/AWS; it fetches the matching ripgrep binary used by the `search` tool.

FROM python:3.12-slim AS builder
ARG RG_VERSION=14.1.1
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN set -eu; ARCH="$(uname -m)"; echo "building for ${ARCH}"; \
    case "${ARCH}" in \
      x86_64)         RG="x86_64-unknown-linux-musl" ;; \
      aarch64|arm64)  RG="aarch64-unknown-linux-gnu" ;; \
      *) echo "unsupported architecture ${ARCH}" >&2; exit 1 ;; \
    esac; \
    curl -fsSL "https://github.com/BurntSushi/ripgrep/releases/download/${RG_VERSION}/ripgrep-${RG_VERSION}-${RG}.tar.gz" \
      | tar -xz --strip-components=1 -C /tmp "ripgrep-${RG_VERSION}-${RG}/rg"; \
    install -m 0755 /tmp/rg /usr/local/bin/rg-static
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir build \
 && pip wheel --no-cache-dir --wheel-dir /wheels .

# ---- CLI image -----------------------------------------------------------------------------------------------------
FROM python:3.12-slim AS cli
RUN apt-get update && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory '*'
COPY --from=builder /usr/local/bin/rg-static /usr/local/bin/rg
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links /wheels ratchet && rm -rf /wheels
ENV RATCHET_HOME=/data
WORKDIR /repo
ENTRYPOINT ["ratchet"]
CMD ["--help"]

# ---- Lambda image ---------------------------------------------------------------------------------------------------
FROM public.ecr.aws/lambda/python:3.12 AS lambda
RUN dnf install -y git-core && dnf clean all
COPY --from=builder /usr/local/bin/rg-static /usr/local/bin/rg
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links /wheels ratchet && rm -rf /wheels
COPY tests/fixtures/sample_repo /opt/sample_repo
ENV SAMPLE_REPO_DIR=/opt/sample_repo TMPDIR=/tmp HOME=/tmp
CMD ["ratchet.lambda_handler.handler"]
