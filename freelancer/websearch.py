"""Generic web search used for trend research."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import httpx

from .config import Settings


@dataclass
class SearchResult:
    title: str
    url: str
    content: str


class WebSearch(Protocol):
    def search(self, query: str, limit: int = 6) -> list[SearchResult]: ...


class TavilyWebSearch:
    def __init__(self, api_key: str, timeout: float = 40.0):
        self.api_key = api_key
        self.timeout = timeout

    def search(self, query: str, limit: int = 6) -> list[SearchResult]:
        resp = httpx.post(
            "https://api.tavily.com/search",
            json={
                "api_key": self.api_key,
                "query": query,
                "max_results": limit,
                "search_depth": "basic",
            },
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return [
            SearchResult(
                title=r.get("title", ""),
                url=r.get("url", ""),
                content=r.get("content", ""),
            )
            for r in resp.json().get("results", [])
        ]


class NullWebSearch:
    """No-op search used when no API key is configured."""

    def search(self, query: str, limit: int = 6) -> list[SearchResult]:
        return []


def build_web_search(settings: Settings) -> WebSearch:
    if settings.tavily_api_key:
        return TavilyWebSearch(settings.tavily_api_key)
    return NullWebSearch()
