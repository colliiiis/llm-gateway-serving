import re

from core.config import settings
from core.schemas import ChatMessage
from resilience.circuit_breaker import CircuitBreaker

_COMPLEX_RE = re.compile(
    r"\b(?:json|schema|sql|clickhouse|traceback|kubernetes|sev-1|select)\b", re.I
)


class ModelRouter:
    "Routes simple queries to fast_model and complex SRE/JSON tasks to strong_model with CB fallback."

    def __init__(self) -> None:
        self.fast_cb = CircuitBreaker(
            settings.fast_model, settings.cb_failure_threshold, settings.cb_recovery_timeout_sec
        )
        self.strong_cb = CircuitBreaker(
            settings.strong_model, settings.cb_failure_threshold, settings.cb_recovery_timeout_sec
        )

    def select_backend(self, requested_model: str, messages: list[ChatMessage]) -> tuple[str, str]:
        "Returns (target_model_name, tier_label)."
        joined = " ".join(m.content for m in messages)
        is_complex = (
            requested_model == settings.strong_model
            or len(messages) > 1
            or len(joined) > 220
            or bool(_COMPLEX_RE.search(joined))
        )

        if is_complex:
            if self.strong_cb.allow_request():
                return settings.strong_model, "strong"
            if self.fast_cb.allow_request():
                return settings.fast_model, "fast_fallback"
            return settings.strong_model, "degraded"

        if self.fast_cb.allow_request():
            return settings.fast_model, "fast"
        if self.strong_cb.allow_request():
            return settings.strong_model, "strong_fallback"
        return settings.fast_model, "degraded"
