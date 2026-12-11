"""Trend research for a client engagement.

Combines live web search (when a Tavily key is configured) with an LLM to
produce a short trend brief and concrete recommendations for improving a
client's social presence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from .llm import LLMClient
from .models import Engagement
from .websearch import SearchResult, WebSearch

TREND_SYSTEM = """You are a senior social media strategist. Using the search
snippets provided (and your own knowledge where snippets are thin), produce a
concise trend brief for the client. Return ONLY JSON with this shape:
{
  "summary": "3-5 sentence overview of what is working right now in this niche",
  "opportunities": ["5-8 concrete, specific actions the brand should take now"],
  "content_ideas": ["5 specific post ideas tied to current trends"]
}
Be specific to the client's niche, platforms and audience. No generic advice.
"""


@dataclass
class TrendReport:
    summary: str = ""
    opportunities: list[str] = field(default_factory=list)
    content_ideas: list[str] = field(default_factory=list)
    sources: list[SearchResult] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    def to_markdown(self) -> str:
        lines = ["## Trend brief", "", self.summary, "", "### Opportunities", ""]
        lines += [f"- {o}" for o in self.opportunities]
        if self.content_ideas:
            lines += ["", "### Content ideas", ""] + [f"- {i}" for i in self.content_ideas]
        if self.sources:
            lines += ["", "### Sources", ""] + [f"- [{s.title or s.url}]({s.url})" for s in self.sources[:8]]
        return "\n".join(lines).strip() + "\n"


def _queries(engagement: Engagement) -> list[str]:
    niche = (engagement.brand_brief or engagement.company or "brand").strip().split("\n")[0][:90]
    platforms = ", ".join(engagement.platforms) or "Instagram, LinkedIn, TikTok"
    year = datetime.now().year
    return [
        f"{niche} social media trends {year}",
        f"{platforms} algorithm changes {year}",
        f"best performing content formats {platforms} {year}",
        f"{engagement.audience or 'audience'} social media engagement tips",
    ]


def research_trends(
    llm: LLMClient,
    engagement: Engagement,
    web_search: WebSearch,
    *,
    extra_queries: list[str] | None = None,
    results_per_query: int = 4,
) -> TrendReport:
    results: list[SearchResult] = []
    for query in (extra_queries or []) + _queries(engagement):
        try:
            results.extend(web_search.search(query, limit=results_per_query))
        except Exception:
            continue

    # De-duplicate by url.
    seen: set[str] = set()
    uniq = []
    for r in results:
        if r.url and r.url not in seen:
            seen.add(r.url)
            uniq.append(r)

    context = "\n\n".join(f"TITLE: {r.title}\nURL: {r.url}\nSNIPPET: {r.content}" for r in uniq[:12])
    user = (
        f"Client: {engagement.company}\nRole: {engagement.role_title}\n"
        f"Platforms: {', '.join(engagement.platforms)}\nAudience: {engagement.audience}\n"
        f"Tone: {engagement.tone}\nGoals: {', '.join(engagement.goals)}\n"
        f"Brand brief:\n{engagement.brand_brief}\n\nSearch snippets:\n{context or '(none available)'}\n"
    )
    try:
        data = llm.complete_json(TREND_SYSTEM, user, temperature=0.4, max_tokens=1200)
    except Exception:
        data = {}

    if isinstance(data, dict):
        summary = str(data.get("summary", "")).strip()
        opportunities = [str(o) for o in data.get("opportunities", []) if str(o).strip()]
        ideas = [str(i) for i in data.get("content_ideas", []) if str(i).strip()]
    else:
        summary, opportunities, ideas = "", [], []

    return TrendReport(summary=summary, opportunities=opportunities, content_ideas=ideas, sources=uniq)
