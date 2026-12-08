from prometheus_client import Counter, Gauge, Histogram

REQUESTS_TOTAL = Counter(
    "gateway_requests_total",
    "Total LLM gateway requests",
    ["backend", "cache_status", "status_code"],
)
TTFT_SECONDS = Histogram(
    "gateway_ttft_seconds",
    "Time to first token in seconds",
    ["cache_status"],
    buckets=(0.002, 0.005, 0.015, 0.05, 0.2, 0.5, 1.5, 5.0, 15.0),
)
CIRCUIT_STATE_GAUGE = Gauge(
    "gateway_circuit_breaker_state",
    "Circuit breaker state (0=CLOSED, 1=OPEN, 2=HALF_OPEN)",
    ["backend"],
)
TOKENS_SAVED_TOTAL = Counter(
    "gateway_tokens_saved_total",
    "Total prompt and completion tokens saved via semantic cache",
)
COST_SAVED_USD_TOTAL = Counter(
    "gateway_cost_saved_usd_total",
    "Estimated USD saved via semantic cache and coalescing",
)
