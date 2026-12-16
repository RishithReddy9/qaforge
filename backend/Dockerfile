# QAForge API. Build from the repository root:  docker build -f backend/Dockerfile -t qaforge-api .
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
# git is needed: the code tool creates branches and pushes them
# upgrade: the base image lags behind Debian's security fixes, and the release scan fails on fixable HIGH/CRITICAL
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends git ca-certificates nodejs npm && rm -rf /var/lib/apt/lists/*
RUN npm install --ignore-scripts --prefix /opt/qaforge-validator typescript@5.9.3
ENV QAFORGE_TYPESCRIPT_COMPILER=/opt/qaforge-validator/node_modules/typescript
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
COPY backend/requirements-safety.txt backend/requirements-safety.txt
COPY backend/requirements-eval.txt backend/requirements-eval.txt
RUN pip install -r backend/requirements.txt -r backend/requirements-safety.txt -r backend/requirements-eval.txt \
    && python -m spacy download en_core_web_lg
COPY backend backend
COPY mcp-servers mcp-servers
COPY seed seed
COPY scripts scripts
# evals/ (golden sets + thresholds) and the sample app: the Evals page starts on-demand DeepEval runs on them, and
# online evals judge live output against the same thresholds
COPY evals evals
COPY sample-app sample-app
COPY project_context.yaml project_context.yaml
# give git an identity and trust the mounted paths
RUN git config --system user.name "QAForge" && git config --system user.email "qaforge@localhost" && git config --system --add safe.directory '*'
RUN useradd -m qaforge && mkdir -p /data && chown -R qaforge /app /data
USER qaforge
ENV QAFORGE_DATA_DIR=/data
WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/auth/status')" || exit 1
# Only the reverse proxy can reach this port, so trusting its X-Forwarded-For is safe. One worker: SQLite and the workflow runner are per-process.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "1"]
