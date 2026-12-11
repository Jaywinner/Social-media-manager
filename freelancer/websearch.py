"""Generic web search used for trend research."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html import unescape
from typing import Protocol

import httpx

from .config import Settings

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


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


def parse_google_news_rss(xml_bytes: bytes, limit: int = 6) -> list[SearchResult]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []
    results: list[SearchResult] = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        description = unescape(re.sub(r"<[^>]+>", " ", item.findtext("description") or ""))
        description = re.sub(r"\s+", " ", description).strip()
        if title and link:
            results.append(SearchResult(title=title, url=link, content=description[:500]))
        if len(results) >= limit:
            break
    return results


class GoogleNewsRSSSearch:
    """Keyless, current web results from Google News RSS."""

    def __init__(self, timeout: float = 30.0):
        self.timeout = timeout

    def search(self, query: str, limit: int = 6) -> list[SearchResult]:
        resp = httpx.get(
            "https://news.google.com/rss/search",
            params={"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"},
            headers={"User-Agent": UA},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return parse_google_news_rss(resp.content, limit)


class NullWebSearch:
    """No-op search used when no provider is available."""

    def search(self, query: str, limit: int = 6) -> list[SearchResult]:
        return []


def build_web_search(settings: Settings) -> WebSearch:
    if settings.tavily_api_key:
        return TavilyWebSearch(settings.tavily_api_key)
    return GoogleNewsRSSSearch()
