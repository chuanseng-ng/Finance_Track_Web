# syntax=docker/dockerfile:1

# ---- Builder stage: compile/install deps into an isolated venv ----
FROM python:3.13-alpine AS builder

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Build toolchain — needed only if a dependency lacks a musllinux wheel and
# must be compiled from source. Lives in the builder stage only, so none of it
# ships in the final image.
RUN apk add --no-cache \
    gcc \
    g++ \
    musl-dev \
    libffi-dev \
    python3-dev \
    openssl-dev \
    cargo \
    make

# Self-contained virtualenv we can copy wholesale into the runtime stage.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# Install exactly the versions pinned in uv.lock (with hashes), so every build
# of a commit gets the same dependencies. uv is installed into the builder's
# system Python, not /opt/venv, so it does not ship in the runtime image.
# `--locked` fails the build if uv.lock is out of sync with pyproject.toml.
# Keeping this layer free of app source means it is cached across code-only
# changes.
ARG UV_VERSION=0.14.0
COPY pyproject.toml uv.lock ./
RUN /usr/local/bin/python -m pip install --no-cache-dir "uv==${UV_VERSION}" && \
    uv export --locked --no-dev --no-emit-project --format requirements.txt \
        -o /tmp/requirements.txt && \
    pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir --prefer-binary --no-deps --require-hashes \
        -r /tmp/requirements.txt

# ---- Runtime stage: slim image with just the venv + app source ----
FROM python:3.13-alpine

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV FLASK_APP=/app/src/main.py
ENV FINANCE_DB_DIR=/app/data
ENV PATH="/opt/venv/bin:$PATH"
# Put the app source on the import path explicitly so `main`, `routes`, `setup`,
# and `db_import` import correctly regardless of the working directory. Some
# container runtimes (notably the Synology Container Manager UI) do not honor the
# image WORKDIR and start the process with cwd `/`, which otherwise breaks the
# relative app import ("Could not import 'main'").
ENV PYTHONPATH=/app/src

# Shared runtime libs the musllinux wheels link against (numpy/pandas pull in
# the C++ runtime). No compilers in this stage.
RUN apk add --no-cache \
    libstdc++ \
    libgcc \
    libgomp

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app

# user_config.yaml is excluded by .dockerignore: supply config at runtime via
# -e FINANCE_* env vars or a read-only bind mount (see docs/deployment.md).
COPY . .

# Fixed ids so PUID/PGID defaults and host-side `chown` advice are stable.
# The source stays root-owned (read-only to the app); only /app/data is the
# app user's.
RUN addgroup -S -g 101 appgroup && \
    adduser -S -D -H -u 100 -G appgroup appuser && \
    mkdir -p /app/data && \
    chown appuser:appgroup /app/data

VOLUME ["/app/data"]

WORKDIR /app/src

EXPOSE 7070

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD wget -qO- http://127.0.0.1:7070/healthz || exit 1

# The entrypoint starts as root, chowns /app/data to PUID:PGID (default
# appuser 100:101) when needed, then drops privileges before running CMD.
# With `docker run --user`, it runs CMD directly.
ENTRYPOINT ["python", "/app/docker/entrypoint.py"]

# Serve with waitress (production WSGI server) instead of the Flask dev server.
# `main:app` resolves via PYTHONPATH=/app/src no matter the working directory.
CMD ["waitress-serve", "--host=0.0.0.0", "--port=7070", "main:app"]
