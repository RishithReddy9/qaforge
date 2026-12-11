# The container generated tests run in before a person reviews them (backend/app/testing/script_runner.py).
# Build:  docker build -f deploy/script-runner.Dockerfile -t qaforge-runner .
# Then set SCRIPT_RUNNER_IMAGE=qaforge-runner on the server that runs QAForge.
#
# Add the libraries your tests import. QAForge passes no secrets in, and the container can reach only the application
# under test.
FROM mcr.microsoft.com/playwright/python:v1.55.0-noble
RUN pip install --no-cache-dir playwright==1.55.0 pytest==8.4.2 pytest-playwright==0.7.1
