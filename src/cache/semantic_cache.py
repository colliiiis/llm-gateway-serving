import hashlib
import json
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


def extract_error_codes(text: str) -> frozenset[str]:
    "Extracts numeric error/status codes so Code 241 never collides with Code 516."
    codes = re.findall(r"\b(?:code|error|errno|status|sev)[:=\s-]*(\d{1,4})\b", text, re.I)
    return frozenset(codes)


def embed_text_fast(text: str, dim: int = 256) -> np.ndarray[Any, Any]:
    "Fast L2-normalized character + word n-gram hash embedding (< 0.2 ms, zero PyTorch RAM)."
    vec = np.zeros(dim, dtype=np.float32)
    clean = re.sub(r"\s+", " ", text.lower().strip())
    words = re.findall(r"[a-z0-9_]+", clean)
    features = words + [clean[i : i + 4] for i in range(max(0, len(clean) - 3))]
    for feat in features:
        h = int(hashlib.blake2b(feat.encode("utf-8"), digest_size=8).hexdigest(), 16)
        idx = h % dim
        sign = 1.0 if (h & 1) == 0 else -1.0
        vec[idx] += sign
    norm = float(np.linalg.norm(vec))
    return (vec / norm) if norm > 0 else vec


@dataclass
class CacheEntry:
    key: str
    tenant_id: str
    model_tier: str
    error_codes: frozenset[str]
    embedding: np.ndarray[Any, Any]
    response_json: str
    saved_tokens: int
    expires_at: float


class SemanticCache:
    "Tenant-isolated vectorized semantic cache with error-code collision guard & LRU/TTL."

    def __init__(
        self, threshold: float = 0.94, max_entries: int = 10000, ttl_seconds: int = 3600
    ) -> None:
        self.threshold = threshold
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._entries: OrderedDict[str, CacheEntry] = OrderedDict()

    def lookup(self, tenant_id: str, model_tier: str, prompt_text: str) -> tuple[str | None, int]:
        now = time.monotonic()
        q_codes = extract_error_codes(prompt_text)
        q_vec = embed_text_fast(prompt_text)

        candidates: list[CacheEntry] = []
        expired_keys: list[str] = []
        for k, entry in self._entries.items():
            if entry.expires_at <= now:
                expired_keys.append(k)
                continue
            if (
                entry.tenant_id == tenant_id
                and entry.model_tier == model_tier
                and entry.error_codes == q_codes
            ):
                candidates.append(entry)

        for k in expired_keys:
            self._entries.pop(k, None)

        if not candidates:
            return None, 0

        mat = np.stack([c.embedding for c in candidates], axis=0)
        sims = mat @ q_vec
        best_idx = int(np.argmax(sims))
        if float(sims[best_idx]) >= self.threshold:
            hit = candidates[best_idx]
            self._entries.move_to_end(hit.key)
            return hit.response_json, hit.saved_tokens
        return None, 0

    def store(
        self,
        tenant_id: str,
        model_tier: str,
        prompt_text: str,
        response_json: str,
        saved_tokens: int,
    ) -> None:
        if len(prompt_text.strip()) < 15:
            return
        key = hashlib.sha256(f"{tenant_id}:{model_tier}:{prompt_text}".encode()).hexdigest()[:24]
        if key in self._entries:
            self._entries.pop(key)
        elif len(self._entries) >= self.max_entries:
            self._entries.popitem(last=False)

        self._entries[key] = CacheEntry(
            key=key,
            tenant_id=tenant_id,
            model_tier=model_tier,
            error_codes=extract_error_codes(prompt_text),
            embedding=embed_text_fast(prompt_text),
            response_json=response_json,
            saved_tokens=saved_tokens,
            expires_at=time.monotonic() + self.ttl_seconds,
        )

    def save_snapshot(self, path: str = "cache_snapshot.json") -> None:
        now = time.monotonic()
        data = [
            {
                "tenant_id": e.tenant_id,
                "model_tier": e.model_tier,
                "error_codes": list(e.error_codes),
                "embedding": e.embedding.tolist(),
                "response_json": e.response_json,
                "saved_tokens": e.saved_tokens,
                "ttl_left": max(1.0, e.expires_at - now),
            }
            for e in self._entries.values()
            if e.expires_at > now
        ]
        Path(path).write_text(json.dumps(data), encoding="utf-8")

    def load_snapshot(self, path: str = "cache_snapshot.json") -> int:
        p = Path(path)
        if not p.exists():
            return 0
        now = time.monotonic()
        items = json.loads(p.read_text(encoding="utf-8"))
        for idx, item in enumerate(items):
            key = f"snap_{idx}_{hashlib.sha256(item['response_json'].encode()).hexdigest()[:12]}"
            self._entries[key] = CacheEntry(
                key=key,
                tenant_id=str(item["tenant_id"]),
                model_tier=str(item["model_tier"]),
                error_codes=frozenset(item.get("error_codes", [])),
                embedding=np.array(item["embedding"], dtype=np.float32),
                response_json=str(item["response_json"]),
                saved_tokens=int(item["saved_tokens"]),
                expires_at=now + float(item.get("ttl_left", 300.0)),
            )
        return len(items)
