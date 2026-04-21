"""Claude client. Primary: Bedrock. Fallback: Anthropic API."""
from __future__ import annotations

import asyncio
import json
from typing import Any

import boto3
from anthropic import Anthropic

from app.config import settings


class LLMClient:
    def __init__(self) -> None:
        self._bedrock = boto3.client("bedrock-runtime", region_name=settings.region)
        self._anthropic = (
            Anthropic(api_key=settings.anthropic_api_key) if settings.anthropic_api_key else None
        )

    async def complete(self, prompt: str, system: str | None = None, max_tokens: int = 1024) -> str:
        try:
            return await asyncio.to_thread(self._bedrock_complete, prompt, system, max_tokens)
        except Exception:
            if self._anthropic is None:
                raise
            return await asyncio.to_thread(self._anthropic_complete, prompt, system, max_tokens)

    def _bedrock_complete(self, prompt: str, system: str | None, max_tokens: int) -> str:
        body: dict[str, Any] = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            body["system"] = system
        response = self._bedrock.invoke_model(modelId=settings.bedrock_model_id, body=json.dumps(body))
        payload = json.loads(response["body"].read())
        return payload["content"][0]["text"]

    def _anthropic_complete(self, prompt: str, system: str | None, max_tokens: int) -> str:
        assert self._anthropic is not None
        kwargs: dict[str, Any] = {
            "model": "claude-3-5-sonnet-20241022",
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            kwargs["system"] = system
        msg = self._anthropic.messages.create(**kwargs)
        return msg.content[0].text


llm_client = LLMClient()
