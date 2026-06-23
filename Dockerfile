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

# Only pyproject.toml is required to resolve+install dependencies (the project
# wheel itself is a thin metadata package; the app runs from the source tree
# copied in the runtime stage). Keeping this layer free of app source means it
# is cached across code-only changes.
COPY pyproject.toml .
RUN pip install --upgrade pip && pip install --prefer-binary .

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

# Shared runtime libs the musllinux wheels link against (numpy/pandas/pillow/
# matplotlib pull in the C++/Fortran runtimes). No compilers in this stage.
RUN apk add --no-cache \
    libstdc++ \
    libgcc \
    libgomp

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app

COPY . .

RUN mkdir -p /app/data && \
    addgroup -S appgroup && adduser -S appuser -G appgroup && \
    chown -R appuser:appgroup /app

VOLUME ["/app/data"]

USER appuser

WORKDIR /app/src

EXPOSE 7070

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD wget -qO- http://127.0.0.1:7070/healthz || exit 1

# Serve with waitress (production WSGI server) instead of the Flask dev server.
# `main:app` resolves via PYTHONPATH=/app/src no matter the working directory.
CMD ["waitress-serve", "--host=0.0.0.0", "--port=7070", "main:app"]
