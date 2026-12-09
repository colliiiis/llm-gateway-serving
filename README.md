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
    C --> D[Complexity Router<br/>Fast vs Strong]
    D --> E{Semantic Cache<br/>NumPy + Tenant}
    E -->|HIT| F[Instant Reply<br/>3.19ms p95]
    E -->|MISS| G[Singleflight<br/>Stampede Guard]
    G --> H[Circuit Breaker<br/>Ollama / Upstream]
    H --> F
    F --> I[Prometheus /metrics<br/>Grafana + FinOps]
```

## Load Benchmark (1,000 Requests, Zipf Workload, 25 Concurrency)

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

## Quickstart

```bash
pip install -r requirements.txt
ruff check src tests locustfile.py && mypy src tests && pytest
PYTHONPATH=src python src/evaluation/load_benchmark.py
PYTHONPATH=src uvicorn api.main:app --host 127.0.0.1 --port 8003
# Full Observability Stack (Gateway + Prometheus + Grafana):
# docker compose up --build
```

## Repository Structure

\\\	ext
llm-gateway-serving/
├── src/                          # Основной исходный код (API, кэш, роутер, безопасность)
├── tests/                        # Модульные и интеграционные тесты
├── Dockerfile                    # Контейнеризация сервиса
├── docker-compose.yml            # Стек мониторинга (Prometheus + Grafana)
└── README.md                     # Описание проекта
\\\

## Configuration

Основные переменные окружения для настройки сервиса описаны в конфигурационном файле репозитория.

## Security & Threat Model

Реализована защита от инъекций, изоляция кэша и механизмы предотвращения перегрузок.

## License

Проект распространяется под лицензией Apache 2.0.
