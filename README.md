
# Transettle

[![CI](https://github.com/karthik-k11/Transettle/actions/workflows/ci.yml/badge.svg)](https://github.com/karthik-k11/Transettle/actions/workflows/ci.yml)

**Every Payment. Every Event. Every Insight.**

Transettle is an UPI Payment Event Intelligence and Reliability Platform designed to simulate, process, analyze, and monitor digital payment events.

## Project objectives

- Build an event-driven payment data platform.
- Process synthetic payment events and operational changes.
- Detect duplicate, delayed, invalid, and inconsistent events.
- Monitor payment success rates and processing reliability.
- Build Bronze, Silver, and Gold analytical data layers.
- Perform payment reconciliation and anomaly detection.
- Implement data quality, observability, lineage, and replay.

## Technology stack

| Area | Technology |
|---|---|
| Language | Python 3.11+ |
| API | FastAPI |
| Database | PostgreSQL |
| Event processing | Python |
| Analytical storage | Parquet |
| Analytical engine | DuckDB |
| Transformations | dbt |
| Orchestration | Prefect |
| Data quality | Great Expectations |
| Testing | Pytest |
| Code quality | Ruff |

Advanced streaming and distributed infrastructure will be introduced in later stages.

## Architecture

The platform is organized around four areas:

1. Operational data — payment records and reference data.
2. Event processing — event validation, deduplication, enrichment, and processing.
3. Analytical data — historical data, reconciliation, and reporting models.
4. Control and observability — data quality, monitoring, lineage, and recovery.

## Data policy

Transettle uses synthetic payment data. It does not require real customer payment credentials, bank account numbers, or private UPI transaction records.

All monetary values are represented in integer paise. Event timestamps use UTC.

## Development

Python version: 3.11

Install dependencies:

```powershell
uv sync --all-groups
```

Run tests:

```powershell
uv run pytest
```

Run lint checks:

```powershell
uv run ruff check .
```

Run the API:

```powershell
uv run uvicorn transettle.api.main:app --reload
```

The API provides `GET /health`, payment creation and retrieval, and payment-event
ingestion and listing. Event ingestion requires an `Idempotency-Key` header;
repeating the same event with that key returns the existing event. Interactive API
documentation is available at `/docs`.

## Local simulator access and database recovery

Transettle simulates payment lifecycles; it does not move real money. Set a private
`AUTH_SECRET_KEY` in the ignored `.env` file before using authenticated endpoints.
Copy `.env.example` to `.env` and set the local PostgreSQL connection string too.
Generate one with:

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Apply database migrations and create an account interactively (the password is not
passed as a command-line argument):

```powershell
uv run alembic upgrade head
uv run transettle-create-user simulator-admin
```

Payment, reconciliation, metrics, and observability endpoints require a bearer
token. Obtain one from `POST /auth/login` with the account username and password.
`/health` and `/ready` remain public for local health checks.

Install the PostgreSQL client tools (`pg_dump` and `pg_restore`) and ensure they
are on `PATH`. Create a custom-format backup, verified with `pg_restore --list`:

```powershell
uv run transettle-db-backup
```

Backups are written under the ignored `backups/` directory. To restore, create a
new, empty local database, set `RESTORE_DATABASE_URL` to that database, then run:

```powershell
$env:RESTORE_DATABASE_URL = "postgresql+psycopg://user:password@localhost:5432/transettle_restore"
uv run transettle-db-restore backups\transettle-YYYYMMDDTHHMMSSffffffZ.dump
```

The restore command refuses a target that already contains public tables and does
not drop existing objects. Keep backups private and periodically test restores.
Payment-event records and their dispositions are restored as stored; this does not
automatically replay deferred events.

## Load testing and monitoring

Run a modest authenticated load test against a running local API:

```powershell
uv run python scripts/load_test.py --base-url http://127.0.0.1:8000 --username simulator-admin --requests 100 --concurrency 10
```

The password is entered through an interactive hidden prompt. Inspect status counts,
throughput, mean latency, p95 latency, and p99 latency before load testing again
with larger request counts.

Set a separate private `MONITORING_SECRET_KEY` of at least 32 bytes in `.env`, then
generate the Prometheus bearer-token file from the same value:

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
# Paste the exact output into .env as MONITORING_SECRET_KEY=<value>, then:
$key = (Get-Content .env | Where-Object { $_ -match '^MONITORING_SECRET_KEY=' } | Select-Object -Last 1).Split('=', 2)[1].Trim()
Set-Content -NoNewline infra\prometheus\bearer.token $key
docker compose -f infra\compose\compose.yaml up -d
```

Prometheus listens only on `127.0.0.1:9090`; Grafana listens only on
`127.0.0.1:3000`. Grafana credentials must be replaced through
`GRAFANA_ADMIN_PASSWORD` rather than the compose default. Alert rules cover target
loss, database readiness, HTTP 5xx rate, and average latency. Alerts are evaluated
by Prometheus; configure an Alertmanager or notification receiver for delivery.

## Project status

The simulator includes payment lifecycle processing, idempotent event ingestion,
synthetic event generation, reconciliation, observability, account authentication,
and local database backup and restore commands.