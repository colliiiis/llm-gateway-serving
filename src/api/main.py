import hashlib
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse, StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from api.metrics import (
    CIRCUIT_STATE_GAUGE,
    COST_SAVED_USD_TOTAL,
    REQUESTS_TOTAL,
    TOKENS_SAVED_TOTAL,
    TTFT_SECONDS,
)
from api.upstream import call_upstream_llm
from cache.coalescer import RequestCoalescer
from cache.semantic_cache import SemanticCache
from core.config import settings
from core.schemas import ChatCompletionRequest, ChatCompletionResponse
from resilience.limiter import DualRateLimiter
from router.model_router import ModelRouter
from security.perimeter import (
    SecurityViolationError,
    derive_tenant_id,
    validate_and_sanitize_messages,
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    cache.load_snapshot()
    try:
        yield
    finally:
        cache.save_snapshot()


app = FastAPI(title="High-Load LLM Gateway & Semantic Cache", version="1.0.0", lifespan=lifespan)
limiter = DualRateLimiter(
    settings.rate_limit_rps, settings.rate_limit_burst, settings.rate_limit_tpm
)
cache = SemanticCache(
    settings.cache_similarity_threshold, settings.cache_max_entries, settings.cache_ttl_seconds
)
coalescer = RequestCoalescer()
router = ModelRouter()


async def _sse_stream(resp: ChatCompletionResponse) -> AsyncIterator[str]:
    text = resp.choices[0].message.content
    for word in text.split(" "):
        chunk = {
            "id": resp.id,
            "object": "chat.completion.chunk",
            "created": resp.created,
            "model": resp.model,
            "choices": [{"index": 0, "delta": {"content": word + " "}, "finish_reason": None}],
        }
        yield f"data: {json.dumps(chunk)}\n\n"
    done_chunk = {
        "id": resp.id,
        "object": "chat.completion.chunk",
        "created": resp.created,
        "model": resp.model,
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
    }
    yield f"data: {json.dumps(done_chunk)}\n\n"
    yield "data: [DONE]\n\n"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics")
def metrics() -> Response:
    CIRCUIT_STATE_GAUGE.labels(backend=settings.fast_model).set(int(router.fast_cb.state))
    CIRCUIT_STATE_GAUGE.labels(backend=settings.strong_model).set(int(router.strong_cb.state))
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/v1/chat/completions", response_model=None)
async def chat_completions(
    req: ChatCompletionRequest,
    x_api_key: str | None = Header(default=None, max_length=256),
    cache_control: str | None = Header(default=None),
) -> Response:
    t0 = time.perf_counter()
    try:
        clean_msgs, prompt_tokens = validate_and_sanitize_messages(req.messages)
    except SecurityViolationError as exc:
        REQUESTS_TOTAL.labels(
            backend="perimeter", cache_status="BLOCKED", status_code=str(exc.status_code)
        ).inc()
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    tenant_id = derive_tenant_id(x_api_key)
    allowed, retry_after, remaining = limiter.check_and_consume(tenant_id, prompt_tokens)
    if not allowed:
        REQUESTS_TOTAL.labels(
            backend="limiter", cache_status="RATE_LIMITED", status_code="429"
        ).inc()
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(retry_after), "X-RateLimit-Remaining": "0"},
        )

    target_model, tier = router.select_backend(req.model, clean_msgs)
    cb = router.strong_cb if target_model == settings.strong_model else router.fast_cb
    prompt_joined = "\n".join(f"{m.role}:{m.content}" for m in clean_msgs)
    bypass_cache = req.temperature > 0.1 or (
        cache_control is not None and "no-cache" in cache_control.lower()
    )

    cache_status = "MISS"
    resp_obj: ChatCompletionResponse | None = None

    if bypass_cache:
        cache_status = "BYPASS"
    else:
        hit_json, saved_toks = cache.lookup(tenant_id, tier, prompt_joined)
        if hit_json is not None:
            cache_status = "HIT"
            resp_obj = ChatCompletionResponse.model_validate_json(hit_json)
            TOKENS_SAVED_TOTAL.inc(saved_toks)
            COST_SAVED_USD_TOTAL.inc(saved_toks * 0.000002)

    if resp_obj is None:
        flight_key = hashlib.sha256(f"{tenant_id}:{tier}:{prompt_joined}".encode()).hexdigest()

        async def _fetch() -> ChatCompletionResponse:
            try:
                res = await call_upstream_llm(req, target_model, clean_msgs)
                cb.record_success()
                return res
            except Exception as err:
                cb.record_failure()
                raise HTTPException(
                    status_code=502, detail="Upstream LLM backend unavailable"
                ) from err

        if bypass_cache:
            resp_obj = await _fetch()
        else:
            fetched, was_coalesced = await coalescer.execute(flight_key, _fetch)
            resp_obj = fetched
            if was_coalesced:
                cache_status = "COALESCED"
                TOKENS_SAVED_TOTAL.inc(resp_obj.usage.total_tokens)
                COST_SAVED_USD_TOTAL.inc(resp_obj.usage.total_tokens * 0.000002)
            elif req.max_tokens >= 64:
                cache.store(
                    tenant_id,
                    tier,
                    prompt_joined,
                    resp_obj.model_dump_json(),
                    resp_obj.usage.total_tokens,
                )

    assert resp_obj is not None
    elapsed_sec = max(0.0001, time.perf_counter() - t0)
    TTFT_SECONDS.labels(cache_status=cache_status).observe(elapsed_sec)
    REQUESTS_TOTAL.labels(backend=target_model, cache_status=cache_status, status_code="200").inc()

    headers = {
        "X-Cache-Status": cache_status,
        "X-Routed-Backend": f"{target_model} ({tier})",
        "X-TTFT-Ms": str(round(elapsed_sec * 1000, 2)),
        "X-RateLimit-Remaining": str(remaining),
    }
    if req.stream:
        return StreamingResponse(
            _sse_stream(resp_obj), media_type="text/event-stream", headers=headers
        )
    return JSONResponse(content=resp_obj.model_dump(), headers=headers)
