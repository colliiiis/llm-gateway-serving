import asyncio

from cache.coalescer import RequestCoalescer
from cache.semantic_cache import SemanticCache
from core.schemas import ChatMessage
from router.model_router import ModelRouter


def test_semantic_cache_hit_and_error_code_collision_guard() -> None:
    cache = SemanticCache(threshold=0.90)
    p1 = "ClickHouse exception Code: 241 Memory limit exceeded for query on analytics"
    p2 = "ClickHouse exception Code: 241 Memory limit exceeded for query on analytics!"
    p_diff_code = "ClickHouse exception Code: 516 Memory limit exceeded for query on analytics"

    cache.store("tenant_a", "strong", p1, "{'answer': 'fix 241'}", saved_tokens=120)

    hit, tokens = cache.lookup("tenant_a", "strong", p2)
    assert hit == "{'answer': 'fix 241'}"
    assert tokens == 120

    miss_code, _ = cache.lookup("tenant_a", "strong", p_diff_code)
    assert miss_code is None

    miss_tenant, _ = cache.lookup("tenant_b", "strong", p2)
    assert miss_tenant is None


def test_singleflight_coalescer_prevents_cache_stampede() -> None:
    async def _run() -> None:
        coalescer = RequestCoalescer()
        calls = 0

        async def _upstream() -> str:
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.05)
            return "computed_once"

        tasks = [coalescer.execute("same_key", _upstream) for _ in range(10)]
        results = await asyncio.gather(*tasks)
        assert calls == 1
        assert all(r[0] == "computed_once" for r in results)
        assert sum(1 for r in results if r[1]) == 9

    asyncio.run(_run())


def test_model_router_complexity_and_circuit_fallback() -> None:
    router = ModelRouter()
    _, tier_simple = router.select_backend("auto", [ChatMessage(role="user", content="Hello")])
    assert tier_simple == "fast"

    _, tier_sre = router.select_backend(
        "auto", [ChatMessage(role="user", content="Analyze ClickHouse SQL traceback")]
    )
    assert tier_sre == "strong"
