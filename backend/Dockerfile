# QAForge API. Build from the repository root:  docker build -f backend/Dockerfile -t qaforge-api .
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
# git is needed: the code tool creates branches and pushes them
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt
COPY backend backend
COPY mcp-servers mcp-servers
COPY seed seed
COPY scripts scripts
COPY sample-app sample-app
COPY project_context.yaml project_context.yaml
# keep the demo repo's git history if it has one; give git an identity and trust the mounted paths
RUN git config --system user.name "QAForge" && git config --system user.email "qaforge@localhost" && git config --system --add safe.directory '*'
RUN useradd -m qaforge && mkdir -p /data && chown -R qaforge /app /data
USER qaforge
ENV QAFORGE_DATA_DIR=/data
WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/auth/status')" || exit 1
# Only the reverse proxy can reach this port, so trusting its X-Forwarded-For is safe. One worker: SQLite and the workflow runner are per-process.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "1"]
