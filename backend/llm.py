"""Async Google Gemini client wrapper with structured JSON validation and retry backoff."""

import asyncio
import json
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from backend.config import settings

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Raised when an LLM request fails or returns unparseable output."""


class GeminiClient:
    """Thread-safe async wrapper around the official google-genai SDK."""

    def __init__(self, max_concurrency: int | None = None):
        limit = max_concurrency or settings.max_concurrency
        self._semaphore = asyncio.Semaphore(max(1, limit))

    @staticmethod
    def _build_client(api_key: str | None) -> genai.Client:
        resolved_key = (api_key or settings.gemini_api_key or "").strip()
        if not resolved_key:
            raise LLMError(
                "Missing GEMINI_API_KEY. Set it in .env or enter it in the dashboard settings."
            )
        return genai.Client(api_key=resolved_key)

    @staticmethod
    def _strip_json_fences(raw: str) -> str:
        text = raw.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()
        return text

    async def _call_with_retry(self, fn, max_retries: int = 3):
        async with self._semaphore:
            for attempt in range(max_retries):
                try:
                    return await asyncio.to_thread(fn)
                except Exception as exc:
                    msg = str(exc).lower()
                    transient = any(
                        token in msg
                        for token in ("429", "resource_exhausted", "quota", "503", "unavailable", "timeout")
                    )
                    if transient and attempt < max_retries - 1:
                        await asyncio.sleep(2.5 * (2**attempt))
                        continue
                    raise LLMError(f"Gemini API error: {exc}") from exc

    async def generate_text(
        self,
        system_prompt: str,
        user_message: str,
        *,
        api_key: str | None = None,
        model: str | None = None,
        temperature: float = 0.75,
    ) -> str:
        client = self._build_client(api_key)
        resolved_model = (model or settings.gemini_model).strip()

        def _sync_call() -> str:
            response = client.models.generate_content(
                model=resolved_model,
                contents=user_message,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=temperature,
                ),
            )
            return (response.text or "").strip()

        return await self._call_with_retry(_sync_call)

    async def generate_json(
        self,
        system_prompt: str,
        user_message: str,
        schema: type[T],
        *,
        api_key: str | None = None,
        model: str | None = None,
        temperature: float = 0.75,
    ) -> T:
        client = self._build_client(api_key)
        resolved_model = (model or settings.gemini_model).strip()

        def _sync_call() -> str:
            response = client.models.generate_content(
                model=resolved_model,
                contents=user_message,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=temperature,
                    response_mime_type="application/json",
                ),
            )
            return (response.text or "").strip()

        raw_text = await self._call_with_retry(_sync_call)
        cleaned = self._strip_json_fences(raw_text)
        try:
            payload = json.loads(cleaned)
            return schema.model_validate(payload)
        except Exception as exc:
            raise LLMError(f"Failed to parse structured JSON response: {exc}") from exc
