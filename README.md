
# Transettle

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

## Project status

The initial Python foundation, payment data model, database migration, payment API,
and idempotent payment-event ingestion and retrieval are in place. Event processing
and analytical pipelines remain under development.