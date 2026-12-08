import asyncio
import json
import random
import time
from pathlib import Path

import httpx

from api.main import app, limiter

SAMPLE_QUERIES: list[str] = [
    "ClickHouse Code: 241 Memory limit exceeded for query on events_local",
    "Kubernetes pod clickhouse-shard-0 terminated with exit code 137 OOMKilled",
    "ClickHouse Keeper Code: 999 session expired quorum lost",
    "PostgreSQL connection timed out on port 5432 billing-api",
    "ClickHouse Code: 516 Authentication failed for analytics user",
    "Nginx ingress 504 upstream timed out proxy_read_timeout",
    "ClickHouse Code: 60 UNKNOWN_TABLE Table audit_log does not exist",
    "Docker daemon socket permission denied unix var run docker.sock",
    "How does ReplacingMergeTree deduplicate rows during background merges?",
    "How to configure max_memory_usage and external aggregation in ClickHouse?",
]


async def run_load_test(total_requests: int = 1000, concurrency: int = 25) -> dict[str, float]:
    limiter.rps = 10000.0
    limiter.burst = 10000
    limiter.tpm = 10000000

    rng = random.Random(42)
    weights = [1.0 / (i + 1) for i in range(len(SAMPLE_QUERIES))]
    workload = rng.choices(SAMPLE_QUERIES, weights=weights, k=total_requests)

    sem = asyncio.Semaphore(concurrency)
    status_counts: dict[str, int] = {"HIT": 0, "MISS": 0, "COALESCED": 0}
    hit_latencies: list[float] = []
    miss_latencies: list[float] = []

    transport = httpx.ASGITransport(app=app)
    t_start = time.perf_counter()
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:

        async def _worker(prompt: str) -> None:
            async with sem:
                t0 = time.perf_counter()
                resp = await client.post(
                    "/v1/chat/completions",
                    json={"model": "auto", "messages": [{"role": "user", "content": prompt}]},
                    headers={"X-API-Key": "bench-tenant"},
                )
                ms = (time.perf_counter() - t0) * 1000.0
                c_stat = resp.headers.get("X-Cache-Status", "MISS")
                status_counts[c_stat] = status_counts.get(c_stat, 0) + 1
                if c_stat in ("HIT", "COALESCED"):
                    hit_latencies.append(ms)
                else:
                    miss_latencies.append(ms)

        await asyncio.gather(*[_worker(q) for q in workload])

    wall_sec = max(0.001, time.perf_counter() - t_start)
    hit_latencies.sort()
    miss_latencies.sort()
    p95_hit = hit_latencies[int(0.95 * (len(hit_latencies) - 1))] if hit_latencies else 0.0
    p95_miss = miss_latencies[int(0.95 * (len(miss_latencies) - 1))] if miss_latencies else 0.0
    saved = status_counts["HIT"] + status_counts["COALESCED"]

    return {
        "total_requests": float(total_requests),
        "throughput_rps": round(total_requests / wall_sec, 1),
        "cache_hit_and_coalesced_rate_pct": round((saved / total_requests) * 100.0, 2),
        "cache_hits": float(status_counts["HIT"]),
        "coalesced_stampede_requests": float(status_counts["COALESCED"]),
        "cache_misses": float(status_counts["MISS"]),
        "p95_cache_miss_ms": round(p95_miss, 2),
        "p95_cache_hit_ms": round(p95_hit, 2),
    }


if __name__ == "__main__":
    metrics = asyncio.run(run_load_test(1000, 25))
    Path("docs/load_benchmark.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps(metrics, indent=2))
