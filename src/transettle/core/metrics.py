from collections import defaultdict
from threading import Lock
from time import monotonic

LATENCY_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


class ApplicationMetrics:
    """Small in-process metrics collector with no third-party dependency."""

    def __init__(self) -> None:
        self._started_at = monotonic()
        self._lock = Lock()
        self._requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self._latency: dict[tuple[str, str, int], list[int]] = defaultdict(
            lambda: [0] * len(LATENCY_BUCKETS)
        )
        self._latency_count: dict[tuple[str, str, int], int] = defaultdict(int)
        self._latency_sum: dict[tuple[str, str, int], float] = defaultdict(float)
        self._database_ready = 0

    def observe_request(
        self,
        *,
        method: str,
        route: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        key = (method, route, status_code)
        with self._lock:
            self._requests[key] += 1
            self._latency_count[key] += 1
            self._latency_sum[key] += duration_seconds
            for index, upper_bound in enumerate(LATENCY_BUCKETS):
                if duration_seconds <= upper_bound:
                    self._latency[key][index] += 1

    def set_database_ready(self, ready: bool) -> None:
        with self._lock:
            self._database_ready = 1 if ready else 0

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            request_items = sorted(
                (
                    {
                        "method": method,
                        "route": route,
                        "status": status,
                        "count": count,
                    }
                    for (method, route, status), count in self._requests.items()
                ),
                key=lambda item: (
                    item["route"],
                    item["method"],
                    item["status"],
                ),
            )
            latency_items = []
            for key in sorted(
                self._latency_count,
                key=lambda item: (item[1], item[0], item[2]),
            ):
                method, route, status = key
                buckets = {}
                for upper_bound, count in zip(
                    LATENCY_BUCKETS,
                    self._latency[key],
                    strict=True,
                ):
                    buckets[f"{upper_bound:g}"] = count
                latency_items.append(
                    {
                        "method": method,
                        "route": route,
                        "status": status,
                        "count": self._latency_count[key],
                        "sum_seconds": round(self._latency_sum[key], 6),
                        "buckets": buckets,
                    }
                )
            return {
                "uptime_seconds": round(monotonic() - self._started_at, 3),
                "database_ready": self._database_ready,
                "requests": request_items,
                "latency": latency_items,
            }

    def reset(self) -> None:
        with self._lock:
            self._started_at = monotonic()
            self._requests.clear()
            self._latency.clear()
            self._latency_count.clear()
            self._latency_sum.clear()
            self._database_ready = 0

    def prometheus(self) -> str:
        snapshot = self.snapshot()
        lines = [
            "# HELP transettle_process_uptime_seconds Time since process metrics started.",
            "# TYPE transettle_process_uptime_seconds gauge",
            f'transettle_process_uptime_seconds {snapshot["uptime_seconds"]}',
            "# HELP transettle_database_ready Whether PostgreSQL readiness succeeded.",
            "# TYPE transettle_database_ready gauge",
            f'transettle_database_ready {snapshot["database_ready"]}',
            "# HELP transettle_http_requests_total Completed HTTP request count.",
            "# TYPE transettle_http_requests_total counter",
        ]
        for request in snapshot["requests"]:
            lines.append(
                "transettle_http_requests_total"
                f'{{method="{request["method"]}",route="{request["route"]}",'
                f'status="{request["status"]}"}} {request["count"]}'
            )

        for latency in snapshot["latency"]:
            labels = (
                f'method="{latency["method"]}",route="{latency["route"]}",'
                f'status="{latency["status"]}"'
            )
            for upper_bound, count in latency["buckets"].items():
                lines.append(
                    "transettle_http_request_duration_seconds_bucket"
                    f"{{{labels},le=\"{upper_bound}\"}} {count}"
                )
            lines.append(
                "transettle_http_request_duration_seconds_bucket"
                f'{{{labels},le="+Inf"}} {latency["count"]}'
            )
            lines.append(
                "transettle_http_request_duration_seconds_sum"
                f"{{{labels}}} {latency['sum_seconds']}"
            )
            lines.append(
                "transettle_http_request_duration_seconds_count"
                f"{{{labels}}} {latency['count']}"
            )
        return "\n".join(lines) + "\n"


application_metrics = ApplicationMetrics()
