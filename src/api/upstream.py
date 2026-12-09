import asyncio
import time
import uuid

from openai import AsyncOpenAI

from core.config import settings
from core.schemas import (
    ChatChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    UsageStats,
)
from security.perimeter import estimate_tokens

_SHARED_CLIENT: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _SHARED_CLIENT
    if _SHARED_CLIENT is None:
        _SHARED_CLIENT = AsyncOpenAI(
            api_key=settings.upstream_api_key, base_url=settings.upstream_base_url
        )
    return _SHARED_CLIENT


async def call_upstream_llm(
    req: ChatCompletionRequest, target_model: str, clean_messages: list[ChatMessage]
) -> ChatCompletionResponse:
    prompt_tokens = sum(estimate_tokens(m.content) for m in clean_messages)

    if settings.gateway_mode == "mock":
        await asyncio.sleep(0.03)
        last_user = clean_messages[-1].content
        reply = f"[{target_model}] Resolved remediation for: {last_user[:90]}"
        comp_tokens = estimate_tokens(reply)
        return ChatCompletionResponse(
            id=f"chatcmpl-{uuid.uuid4().hex[:12]}",
            created=int(time.time()),
            model=target_model,
            choices=[ChatChoice(message=ChatMessage(role="assistant", content=reply))],
            usage=UsageStats(
                prompt_tokens=prompt_tokens,
                completion_tokens=comp_tokens,
                total_tokens=prompt_tokens + comp_tokens,
            ),
        )

    client = _get_client()
    api_msgs = [{"role": m.role, "content": m.content} for m in clean_messages]
    resp = await client.chat.completions.create(
        model=target_model,
        messages=api_msgs,  # type: ignore[arg-type]
        temperature=req.temperature,
        max_tokens=req.max_tokens,
    )
    text = resp.choices[0].message.content or ""
    comp_tokens = resp.usage.completion_tokens if resp.usage else estimate_tokens(text)
    return ChatCompletionResponse(
        id=resp.id,
        created=resp.created,
        model=target_model,
        choices=[ChatChoice(message=ChatMessage(role="assistant", content=text))],
        usage=UsageStats(
            prompt_tokens=prompt_tokens,
            completion_tokens=comp_tokens,
            total_tokens=prompt_tokens + comp_tokens,
        ),
    )
