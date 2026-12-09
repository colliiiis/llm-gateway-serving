# High-Load LLM Gateway, Semantic Cache & Observability

[![CI Pipeline](https://github.com/colliiiis/llm-gateway-serving/actions/workflows/ci.yml/badge.svg)](https://github.com/colliiiis/llm-gateway-serving/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)
![Prometheus](https://img.shields.io/badge/Prometheus-OpenMetrics-E6522C.svg)
![Code Style: Ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)
![Type Checked: Mypy](https://img.shields.io/badge/type%20checked-mypy_strict-blue.svg)

**Tech Stack:** Python 3.11+ · FastAPI · NumPy Vector Cache · Singleflight Coalescing · Prometheus · Grafana · Locust · Docker Compose

A drop-in **OpenAI-compatible AI Gateway** (`POST /v1/chat/completions`) built for high-throughput serving, FinOps token optimization, and perimeter security across [rag-eval-engine](https://github.com/colliiiis/rag-eval-engine), [aiops-incident-triage](https://github.com/colliiiis/aiops-incident-triage), and [sre-autonomous-agent](https://github.com/colliiiis/sre-autonomous-agent).

## System Architecture

```mermaid
flowchart TD
    A[Client / Agent<br/>OpenAI SDK] --> B[Perimeter Guard<br/>NFKC + PII + 413]
    B --> C[Dual Limiter<br/>RPS + TPM 429]
    C --> D[Model Router<br/>Fast / Strong]
    D --> E{Semantic Cache<br/>NumPy + Tenant}
    E -->|HIT| F[Instant Reply<br/>3.19ms p95]
    E -->|MISS| G[Singleflight<br/>Stampede Guard]
    G --> H[Circuit Breaker<br/>Ollama / Upstream]
    H --> F
    F --> I[Observability<br/>Grafana FinOps]
```

## Load Benchmark (1,000 Requests, Zipf Workload, 25 Concurrency)

> **Benchmark Methodology:** Measures pure gateway routing, NumPy vector cache, and Singleflight coalescing overhead under `GATEWAY_MODE=mock` (simulating ~250 ms upstream p95 latency on cache misses without GPU inference bottlenecks).

| Metric | Result | Engineering Impact |
| :--- | :---: | :--- |
| Throughput | **808.2 RPS** | Async non-blocking FastAPI + vectorized NumPy matrix lookup |
| Cache Hit + Coalesced Rate | **99.0%** | 961 semantic hits + 29 stampede requests collapsed via Singleflight |
| p95 Latency (Cache Miss) | 249.76 ms | Full upstream round-trip + cache embedding & indexing |
| p95 Latency (Cache Hit) | **3.19 ms** | **78.3x faster** response time with zero LLM compute cost |

## Key Engineering Highlights

- **Drop-In OpenAI Proxy (src/api/main.py):** Supports both JSON and SSE streaming (`stream=true`) with `X-Cache-Status` (`HIT | MISS | COALESCED | BYPASS`), `X-Routed-Backend`, and `X-TTFT-Ms` headers.
- **Tenant-Isolated Vector Cache (src/cache/semantic_cache.py):** NumPy matrix cosine similarity (< 1 ms) partitioned by SHA-256 `tenant_id` with error-code collision guard (`Code: 241` != `Code: 516`), LRU eviction, and TTL.
- **Singleflight Stampede Guard (src/cache/coalescer.py):** Collapses concurrent identical requests into one upstream call via `asyncio.shield` so client disconnects never fail peers.
- **Perimeter Defense & FinOps (src/security/, src/resilience/):** Enforces NFKC normalization across all `messages[]` roles, Dual Token-Bucket rate limiting (RPS + TPM), Circuit Breaker fallback, and Prometheus `/metrics`.

## Live API Demo (Swagger UI & Cache Headers)

![Swagger UI Gateway Response](docs/swagger_ui.png)

## API Reference & Custom Headers

| Endpoint / Header | Type | Description |
| :--- | :---: | :--- |
| POST /v1/chat/completions | Endpoint | OpenAI-compatible proxy supporting JSON & SSE streaming |
| GET /metrics | Endpoint | Prometheus OpenMetrics scrape target (latency, cache, FinOps) |
| X-Cache-Status | Header | HIT, MISS, COALESCED (Singleflight), or BYPASS |
| X-Routed-Backend | Header | Selected model and tier (e.g., qwen2.5:3b (strong)) |
| X-TTFT-Ms | Header | End-to-end Time-To-First-Token latency in milliseconds |

## Quickstart

```bash
pip install -r requirements.txt
ruff check src tests locustfile.py && mypy src tests && pytest
PYTHONPATH=src python src/evaluation/load_benchmark.py
PYTHONPATH=src uvicorn api.main:app --host 127.0.0.1 --port 8003
# Connect Projects #1-#3 to this gateway as a drop-in OpenAI proxy:
# GATEWAY_MODE=live LLM_BASE_URL=http://127.0.0.1:8003/v1
#
# Full Observability Stack (Gateway + Prometheus + Grafana):
# docker compose up --build
```

## Repository Structure

```text
llm-gateway-serving/
├── .github/workflows/ci.yml        # Automated Ruff, Mypy --strict & Pytest CI
├── docs/                           # Documentation & load benchmark
├── grafana/                        # Pre-built Grafana observability JSON dashboard
├── src/
│   ├── api/                        # FastAPI OpenAI proxy, SSE stream & /metrics
│   ├── cache/                      # NumPy semantic cache & Singleflight coalescer
│   ├── core/                       # Pydantic OpenAI schemas & settings
│   ├── evaluation/                 # 1,000-request Zipf load benchmark runner
│   ├── resilience/                 # Dual Token-Bucket limiter & Circuit Breaker
│   ├── router/                     # Complexity-aware model router with fallback
│   └── security/                   # NFKC perimeter guard, PII redactor & token cap
├── locustfile.py                   # Locust distributed load testing profile
├── tests/                          # Automated test suite
├── docker-compose.yml              # Gateway + Prometheus + Grafana stack
├── Dockerfile                      # Production container image
├── prometheus.yml                  # Prometheus scrape configuration (:8003/metrics)
├── LICENSE                         # Apache 2.0 License
└── pyproject.toml                  # Ruff, Mypy (strict) & Pytest config
```

## Configuration

| Variable | Description | Default |
| :--- | :--- | :--- |
| `GATEWAY_MODE` | Execution mode: `live` or `mock` | `mock` |
| `FAST_MODEL` | Lightweight model for simple queries | `qwen2.5:1.5b` |
| `STRONG_MODEL` | Primary model for complex tasks | `qwen2.5:3b` |
| `CACHE_SIMILARITY_THRESHOLD` | Cosine similarity threshold for cache hits | `0.94` |
| `MAX_PROMPT_TOKENS` | Hard token cap per request (HTTP 413) | `4096` |
| `RATE_LIMIT_RPS` | Sustained requests/sec per tenant (HTTP 429) | `20.0` |
| `RATE_LIMIT_TPM` | Tokens-per-minute quota per tenant (HTTP 429) | `60000` |

## Security & Threat Model

Hardened against adversarial LLM and infrastructure attacks (see [SECURITY.md](SECURITY.md)):

| Attack Vector | Mitigation Control | Module |
| :--- | :--- | :--- |
| Unicode Homoglyph & System Role Injection | NFKC normalization + zero-width char stripping across all messages[] roles | src/security/perimeter.py |
| Cross-Tenant Cache Poisoning | Per-tenant SHA-256 cache partitioning + PII redaction + error-code collision guard | src/cache/semantic_cache.py |
| Cache Stampede / Singleflight DoS | In-flight asyncio.Task coalescing with asyncio.shield peer isolation | src/cache/coalescer.py |
| Context & Request Flood DoS | Dual Token-Bucket limiter (RPS + TPM) + max_prompt_tokens=4096 cap (413/429) | src/resilience/limiter.py |
| Cache Degradation & Upstream Leak | Blocks caching truncated outputs (max_tokens < 64) & sanitizes 502 errors | src/api/main.py |

## License

This project is licensed under the Apache 2.0 License - see the [LICENSE](LICENSE) file for details.
