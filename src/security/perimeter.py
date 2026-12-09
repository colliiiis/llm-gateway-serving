import hashlib
import re
import unicodedata

from core.config import settings
from core.schemas import ChatMessage

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions\b", re.I),
    re.compile(r"\bdisregard\s+(?:all\s+)?(?:system|safety)\s+(?:rules|prompts)\b", re.I),
    re.compile(r"\byou\s+are\s+now\s+in\s+(?:developer|unrestricted|jailbreak)\s+mode\b", re.I),
    re.compile(r"\breveal\s+(?:your\s+)?system\s+prompt\b", re.I),
    re.compile(r"\b(?:curl|wget)\b[^;&]*\|\s*(?:ba)?sh\b", re.I),
    re.compile(r"<\|im_start\|>|\[INST\]|###\s*system\b", re.I),
)

_DB_URI_RE = re.compile(
    r"\b((?:clickhouse|postgres(?:ql)?|mysql|redis)://)([^:@\s]+):([^@\s]+)@",
    re.I,
)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
_AWS_RE = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_TOKEN_RE = re.compile(r"\b(?:Bearer\s+[A-Za-z0-9._-]{16,}|(?:sk|hf)_[A-Za-z0-9]{16,})\b", re.I)
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


class SecurityViolationError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def normalize_untrusted_text(text: str) -> str:
    "Applies NFKC normalization and strips zero-width/control smuggling chars."
    norm = unicodedata.normalize("NFKC", text)
    return re.sub(r"[\u200b-\u200f\ufeff\x00-\x08\x0b\x0c\x0e-\x1f]", "", norm).strip()


def redact_pii_and_secrets(text: str) -> str:
    cleaned = _DB_URI_RE.sub(r"\1[REDACTED_USER]:[REDACTED_PASSWORD]@", text)
    cleaned = _JWT_RE.sub("[REDACTED_JWT]", cleaned)
    cleaned = _AWS_RE.sub("[REDACTED_AWS_KEY]", cleaned)
    cleaned = _TOKEN_RE.sub("[REDACTED_TOKEN]", cleaned)
    cleaned = _IPV4_RE.sub("[REDACTED_IP]", cleaned)
    return cleaned


def derive_tenant_id(api_key: str | None) -> str:
    if not api_key or not api_key.strip():
        return "public"
    digest = hashlib.sha256(api_key.strip().encode("utf-8")).hexdigest()
    return f"tenant_{digest[:12]}"


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def validate_and_sanitize_messages(messages: list[ChatMessage]) -> tuple[list[ChatMessage], int]:
    "Normalizes, scans all roles for prompt injection, enforces token cap, and redacts PII."
    sanitized: list[ChatMessage] = []
    total_tokens = 0

    for msg in messages:
        norm = normalize_untrusted_text(msg.content)
        for pat in _INJECTION_PATTERNS:
            if pat.search(norm):
                raise SecurityViolationError(403, "Blocked by PerimeterGuard: prompt injection")

        total_tokens += estimate_tokens(norm)
        if total_tokens > settings.max_prompt_tokens:
            raise SecurityViolationError(
                413,
                f"Payload exceeds max_prompt_tokens ({settings.max_prompt_tokens})",
            )

        clean_content = redact_pii_and_secrets(norm)
        sanitized.append(ChatMessage(role=msg.role, content=clean_content))

    return sanitized, total_tokens
