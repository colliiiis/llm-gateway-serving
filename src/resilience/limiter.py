import time
from dataclasses import dataclass


@dataclass
class _BucketState:
    req_tokens: float
    tok_budget: float
    last_refill: float


class DualRateLimiter:
    "Token-Bucket rate limiter enforcing both RPS and Tokens-Per-Minute (TPM)."

    def __init__(self, rps: float = 20.0, burst: int = 40, tpm: int = 60000) -> None:
        self.rps = rps
        self.burst = float(burst)
        self.tpm = float(tpm)
        self._buckets: dict[str, _BucketState] = {}

    def check_and_consume(self, tenant_id: str, prompt_tokens: int) -> tuple[bool, float, int]:
        "Returns (allowed, retry_after_sec, remaining_requests)."
        now = time.monotonic()
        if len(self._buckets) > 10000:
            cutoff = now - 300.0
            self._buckets = {k: v for k, v in self._buckets.items() if v.last_refill >= cutoff}

        st = self._buckets.get(tenant_id)
        if st is None:
            st = _BucketState(req_tokens=self.burst, tok_budget=self.tpm, last_refill=now)
            self._buckets[tenant_id] = st

        elapsed = max(0.0, now - st.last_refill)
        st.req_tokens = min(self.burst, st.req_tokens + elapsed * self.rps)
        st.tok_budget = min(self.tpm, st.tok_budget + elapsed * (self.tpm / 60.0))
        st.last_refill = now

        if st.req_tokens < 1.0:
            retry_after = max(0.1, (1.0 - st.req_tokens) / max(0.1, self.rps))
            return False, round(retry_after, 2), 0

        if st.tok_budget < float(prompt_tokens):
            deficit = float(prompt_tokens) - st.tok_budget
            retry_after = max(1.0, deficit / max(1.0, self.tpm / 60.0))
            return False, round(retry_after, 2), int(st.req_tokens)

        st.req_tokens -= 1.0
        st.tok_budget -= float(prompt_tokens)
        return True, 0.0, int(st.req_tokens)
