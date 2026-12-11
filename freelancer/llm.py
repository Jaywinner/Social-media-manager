"""LLM access for the deterministic toolkit.

The autonomous orchestration loop uses the OpenHands SDK ``Agent`` (see
:mod:`freelancer.agent`).  The bounded toolkit operations (CV tailoring, cover
letters, content plans, email triage) use this thin OpenAI-compatible client so
they stay easy to test with a fake.

Any OpenAI-compatible endpoint works: OpenAI, Azure OpenAI, a local vLLM
server, or the OpenHands agent-server used in this environment.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import httpx

from .config import Settings


@dataclass
class LLMConfig:
    model: str
    api_key: str | None = None
    base_url: str | None = None
    temperature: float = 0.4
    max_tokens: int = 2000


@runtime_checkable
class LLMClient(Protocol):
    def complete(self, system: str, user: str, *, temperature: float | None = None, max_tokens: int | None = None) -> str: ...

    def complete_json(self, system: str, user: str, **kwargs: Any) -> Any: ...


def extract_json(text: str) -> Any:
    """Best-effort extraction of a JSON object/array from an LLM response."""
    text = text.strip()
    # Strip markdown code fences.
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Find the first balanced {...} or [...] block.
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        if start == -1:
            continue
        depth = 0
        in_str = False
        escape = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start : i + 1])
                    except json.JSONDecodeError:
                        break
    raise ValueError(f"Could not extract JSON from LLM response: {text[:200]!r}")


class OpenAICompatibleClient:
    """Minimal OpenAI-compatible chat client using httpx."""

    def __init__(self, config: LLMConfig, *, timeout: float = 120.0):
        self.config = config
        self.timeout = timeout
        base = (config.base_url or "https://api.openai.com/v1").rstrip("/")
        self.url = f"{base}/chat/completions"

    def complete(
        self,
        system: str,
        user: str,
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": self.config.max_tokens if max_tokens is None else max_tokens,
        }
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                resp = httpx.post(self.url, json=payload, headers=headers, timeout=self.timeout)
                if resp.status_code in {429, 500, 502, 503, 504}:
                    raise httpx.HTTPStatusError(
                        f"transient {resp.status_code}", request=resp.request, response=resp
                    )
                resp.raise_for_status()
                data = resp.json()
                return data["choices"][0]["message"]["content"] or ""
            except (httpx.HTTPError, KeyError, IndexError) as exc:  # pragma: no cover - network path
                last_error = exc
                if attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
        raise RuntimeError(f"LLM request failed: {last_error}")  # pragma: no cover

    def complete_json(self, system: str, user: str, **kwargs: Any) -> Any:
        text = self.complete(system, user, **kwargs)
        return extract_json(text)


class FakeLLMClient:
    """Deterministic fake used by tests.

    ``responder`` receives ``(system, user)`` and returns a string.  A list of
    strings can be supplied instead; responses are returned in order and the
    last one repeats.
    """

    def __init__(self, responder: Any = None):
        self.responder = responder
        self.calls: list[tuple[str, str]] = []
        self._index = 0

    def complete(self, system: str, user: str, *, temperature: float | None = None, max_tokens: int | None = None) -> str:
        self.calls.append((system, user))
        if callable(self.responder):
            return self.responder(system, user)
        if isinstance(self.responder, list):
            if not self.responder:
                return ""
            value = self.responder[min(self._index, len(self.responder) - 1)]
            self._index += 1
            return value
        if isinstance(self.responder, str):
            return self.responder
        return f"[fake-llm] {user[:80]}"

    def complete_json(self, system: str, user: str, **kwargs: Any) -> Any:
        return extract_json(self.complete(system, user, **kwargs))


def get_llm(settings: Settings) -> LLMClient:
    if not settings.llm_api_key:
        raise RuntimeError(
            "No LLM credentials configured. Set LLM_API_KEY (and optionally LLM_MODEL / "
            "LLM_BASE_URL), or OPENAI_API_KEY, or run inside the OpenHands agent-server "
            "with SESSION_API_KEY set."
        )
    cfg = LLMConfig(
        model=settings.agent_model or settings.llm_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
    )
    return OpenAICompatibleClient(cfg)
