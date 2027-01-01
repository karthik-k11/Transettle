import argparse
import asyncio
import getpass
import statistics
import time
from dataclasses import dataclass
from uuid import uuid4

import httpx2


@dataclass(frozen=True)
class LoadResult:
    status_codes: dict[int, int]
    durations_ms: list[float]


async def login(client: httpx2.AsyncClient, username: str, password: str) -> str:
    response = await client.post(
        "/auth/login",
        json={"username": username, "password": password},
    )
    response.raise_for_status()
    return response.json()["access_token"]


async def create_payment(
    client: httpx2.AsyncClient,
    token: str,
    request_number: int,
) -> tuple[int, float]:
    started = time.perf_counter()
    response = await client.post(
        "/payments",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": f"load-test-{uuid4()}",
        },
        json={
            "amount_paise": 100 + request_number,
            "currency": "INR",
            "payer_id": f"load-payer-{request_number}",
            "payee_id": f"load-payee-{request_number}",
        },
    )
    duration_ms = (time.perf_counter() - started) * 1000
    return response.status_code, duration_ms


async def run_load_test(
    *,
    base_url: str,
    username: str,
    password: str,
    requests: int,
    concurrency: int,
) -> LoadResult:
    limits = httpx2.Limits(
        max_connections=concurrency,
        max_keepalive_connections=concurrency,
    )
    async with httpx2.AsyncClient(
        base_url=base_url,
        timeout=30,
        limits=limits,
    ) as client:
        token = await login(client, username, password)
        semaphore = asyncio.Semaphore(concurrency)

        async def bounded_request(request_number: int) -> tuple[int, float]:
            async with semaphore:
                return await create_payment(client, token, request_number)

        outcomes = await asyncio.gather(
            *(bounded_request(number) for number in range(requests))
        )

    status_counts: dict[int, int] = {}
    durations: list[float] = []
    for status_code, duration_ms in outcomes:
        status_counts[status_code] = status_counts.get(status_code, 0) + 1
        durations.append(duration_ms)

    return LoadResult(status_counts=status_counts, durations_ms=durations)


def percentile(values: list[float], percentage: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((percentage / 100) * len(ordered) - 1))
    return ordered[max(index, 0)]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run an authenticated payment creation load test.",
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--username", required=True)
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=10)
    args = parser.parse_args()

    if args.requests < 1 or args.concurrency < 1:
        parser.error("requests and concurrency must be positive")
    password = getpass.getpass("Password: ")
    if not password:
        parser.error("password is required")

    started = time.perf_counter()
    result = asyncio.run(
        run_load_test(
            base_url=args.base_url,
            username=args.username,
            password=password,
            requests=args.requests,
            concurrency=args.concurrency,
        )
    )
    elapsed = time.perf_counter() - started
    print(f"Status counts: {result.status_codes}")
    print(f"Elapsed: {elapsed:.3f}s")
    print(f"Throughput: {args.requests / elapsed:.2f} requests/s")
    print(f"Mean latency: {statistics.mean(result.durations_ms):.2f} ms")
    print(f"p95 latency: {percentile(result.durations_ms, 95):.2f} ms")
    print(f"p99 latency: {percentile(result.durations_ms, 99):.2f} ms")


if __name__ == "__main__":
    main()
