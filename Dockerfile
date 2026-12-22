FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# The commit, so that the running version can tell which one it is (X-Commit on /api/game/stats).
ARG GIT_SHA=
ENV GIT_SHA=$GIT_SHA

# Not root. The group stays 0 so that a root-owned mails.json (0640) can be mounted.
USER 10001:0

CMD ["gunicorn", "main:app", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8000", "--workers", "4"]
