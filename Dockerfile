FROM python:3.13-alpine

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV FLASK_APP=main.py
ENV FINANCE_DB_DIR=/app/data

WORKDIR /app

RUN apk add --no-cache \
    gcc \
    g++ \
    musl-dev \
    libffi-dev \
    python3-dev \
    openssl-dev \
    cargo \
    make

COPY requirements.txt .
RUN pip install --upgrade pip && pip install --prefer-binary -r requirements.txt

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

CMD ["flask", "run", "--host=0.0.0.0", "--port=7070"]
