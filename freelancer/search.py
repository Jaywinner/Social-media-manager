"""Job discovery providers and ingestion.

Providers return :class:`Job` objects.  Ingestion de-duplicates by content hash
so the same posting found twice (or on two boards) is stored once.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

import httpx

from .config import Settings
from .llm import LLMClient
from .models import Job, content_hash
from .storage import Repository

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class JobProvider(Protocol):
    name: str

    def search_jobs(self, queries: list[str], location: str = "", limit: int = 20) -> list[Job]: ...


def _job_from_dict(data: dict[str, Any], source: str) -> Job:
    job = Job(
        title=str(data.get("title", "")).strip() or "Untitled role",
        company=str(data.get("company", "")).strip(),
        location=str(data.get("location", "")).strip(),
        remote=data.get("remote") if isinstance(data.get("remote"), bool) else None,
        salary=str(data.get("salary", "")).strip(),
        url=str(data.get("url", "")).strip(),
        source=source,
        description=str(data.get("description", "")).strip(),
        requirements=[str(r) for r in data.get("requirements", []) or []],
        tags=[str(t) for t in data.get("tags", []) or []],
        posted_at=str(data.get("posted_at", "")).strip(),
    )
    job.ensure_hash()
    return job


class MockJobProvider:
    """Returns a fixed list of jobs (used in tests and offline demos)."""

    name = "mock"

    def __init__(self, jobs: list[Job | dict[str, Any]]):
        self._jobs = [j if isinstance(j, Job) else _job_from_dict(j, "mock") for j in jobs]

    def search_jobs(self, queries: list[str], location: str = "", limit: int = 20) -> list[Job]:
        return self._jobs[:limit]


class FileJobProvider:
    """Reads jobs from a JSON file containing a list of job objects."""

    name = "file"

    def __init__(self, path: str | Path):
        self.path = Path(path)
        data = json.loads(self.path.read_text())
        if isinstance(data, dict):
            data = data.get("jobs", [])
        self._jobs = [_job_from_dict(d, f"file:{self.path.name}") for d in data]

    def search_jobs(self, queries: list[str], location: str = "", limit: int = 20) -> list[Job]:
        return self._jobs[:limit]


class DemoJobProvider(FileJobProvider):
    """Bundled sample postings so the agent is useful with zero configuration."""

    name = "demo"

    def __init__(self) -> None:
        super().__init__(FIXTURES / "sample_jobs.json")


TAVILY_EXTRACT_SYSTEM = """You extract structured job postings from web search
results. Return ONLY a JSON array. Each element must have: title, company,
location, remote (true/false/null), salary, url, description (2-4 sentences),
requirements (array of short strings). Never invent a company or url: if a field
is unknown, use "" or null. Only include results that are genuine job postings
for a social media / content role.
"""


class TavilyJobProvider:
    """Uses the Tavily search API, then an LLM to structure the results."""

    name = "tavily"

    def __init__(self, api_key: str, llm: LLMClient | None = None, *, timeout: float = 40.0):
        self.api_key = api_key
        self.llm = llm
        self.timeout = timeout

    def _raw_search(self, query: str, limit: int) -> list[dict[str, Any]]:
        resp = httpx.post(
            "https://api.tavily.com/search",
            json={
                "api_key": self.api_key,
                "query": query,
                "max_results": min(limit, 10),
                "search_depth": "basic",
                "include_raw_content": False,
            },
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json().get("results", [])

    def search_jobs(self, queries: list[str], location: str = "", limit: int = 20) -> list[Job]:
        results: list[dict[str, Any]] = []
        per_query = max(3, limit // max(1, len(queries)))
        for query in queries:
            full = f"{query} {location}".strip()
            try:
                results.extend(self._raw_search(full, per_query))
            except httpx.HTTPError:
                continue
        if not results:
            return []

        if self.llm is not None:
            jobs = self._extract_with_llm(results)
            if jobs:
                return jobs[:limit]

        # Heuristic fallback: treat each result as a job with best-effort fields.
        jobs = []
        for r in results:
            title = r.get("title", "")
            url = r.get("url", "")
            jobs.append(
                _job_from_dict(
                    {
                        "title": title.split(" - ")[0].split(" | ")[0].strip(),
                        "company": "",
                        "location": location,
                        "url": url,
                        "description": r.get("content", ""),
                    },
                    "tavily",
                )
            )
        return jobs[:limit]

    def _extract_with_llm(self, results: list[dict[str, Any]]) -> list[Job]:
        blob = "\n\n".join(
            f"TITLE: {r.get('title','')}\nURL: {r.get('url','')}\nSNIPPET: {r.get('content','')}"
            for r in results
        )
        try:
            data = self.llm.complete_json(
                TAVILY_EXTRACT_SYSTEM, f"Search results:\n\n{blob}", temperature=0.1, max_tokens=2500
            )
        except Exception:
            return []
        if isinstance(data, dict):
            data = data.get("jobs", [])
        if not isinstance(data, list):
            return []
        return [_job_from_dict(d, "tavily") for d in data if isinstance(d, dict)]


def build_provider(settings: Settings, llm: LLMClient | None = None) -> JobProvider:
    provider = (settings.search_provider or "tavily").lower()
    if provider == "demo":
        return DemoJobProvider()
    if provider == "file":
        path = settings.data_dir / "jobs_source.json"
        if path.exists():
            return FileJobProvider(path)
        return DemoJobProvider()
    if provider == "tavily" and settings.tavily_api_key:
        return TavilyJobProvider(settings.tavily_api_key, llm)
    # No key configured: fall back to the bundled demo postings so the agent
    # still has something useful to work with.
    return DemoJobProvider()


def ingest_jobs(repo: Repository, jobs: list[Job]) -> list[Job]:
    """Persist jobs, skipping duplicates. Returns only newly added jobs."""
    added: list[Job] = []
    seen: set[str] = set()
    for job in jobs:
        h = job.ensure_hash()
        if h in seen:
            continue
        seen.add(h)
        if repo.add_job(job):
            added.append(job)
    return added


def search_and_ingest(
    provider: JobProvider,
    repo: Repository,
    queries: list[str],
    location: str = "",
    limit: int = 20,
) -> tuple[list[Job], int]:
    """Run a search and ingest results. Returns (new_jobs, total_found)."""
    found = provider.search_jobs(queries, location=location, limit=limit)
    # Also de-dupe within the batch before hitting the database.
    uniq: dict[str, Job] = {}
    for job in found:
        uniq.setdefault(content_hash(job.company, job.title, job.url or job.location), job)
    added = ingest_jobs(repo, list(uniq.values()))
    return added, len(uniq)
