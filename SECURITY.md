# Security Policy — High-Load LLM Gateway & Semantic Cache

| Attack Vector | Mitigation Control | Module |
| :--- | :--- | :--- |
| Unicode Homoglyph & System Role Injection | NFKC normalization + zero-width char stripping across all messages[] roles | src/security/perimeter.py |
| Cross-Tenant Cache Poisoning | Per-tenant SHA-256 cache partitioning + PII redaction + error-code collision guard | src/cache/semantic_cache.py |
| Cache Stampede / Singleflight DoS | In-flight asyncio.Task coalescing with asyncio.shield peer isolation | src/cache/coalescer.py |
| Context & Request Flood DoS | Dual Token-Bucket limiter (RPS + TPM) + max_prompt_tokens=4096 cap (413/429) | src/resilience/limiter.py |