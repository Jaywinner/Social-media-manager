"""Job discovery providers and ingestion.

Providers return :class:`Job` objects.  Ingestion de-duplicates by content hash
so the same posting found twice (or on two boards) is stored once.
"""

from __future__ import annotations

import json
import re
import time
from html import unescape
from pathlib import Path
from typing import Any, Protocol

import httpx

from .config import Settings
from .llm import LLMClient
from .models import Job
from .storage import Repository

FIXTURES = Path(__file__).resolve().parent / "fixtures"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


class JobProvider(Protocol):
    name: str

    def search_jobs(self, queries: list[str], location: str = "", limit: int = 20) -> list[Job]: ...


def _strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", unescape(text)).strip()


# Titles this role actually does. Broad marketing terms ("marketing", "growth",
# "demand generation") used to match too, which flooded the queue with
# non-social roles from the general job boards.
TITLE_KEYWORDS = (
    "social media", "social", "content", "community", "copywriter",
    "copywriting", "creator", "influencer", "communications",
)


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


_LINKEDIN_CACHE: dict[tuple[str, str], tuple[float, list[Job]]] = {}
_JSON_CACHE: dict[str, tuple[float, Any]] = {}


def _get_json(url: str, *, params: dict[str, Any] | None = None, timeout: float = 40.0) -> Any:
    key = url + "?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
    cached = _JSON_CACHE.get(key)
    if cached and time.time() - cached[0] < 600:
        return cached[1]
    resp = httpx.get(url, params=params, headers={"User-Agent": UA}, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    _JSON_CACHE[key] = (time.time(), data)
    return data


def parse_linkedin_jobs(html_text: str, limit: int = 25) -> list[Job]:
    """Parse public LinkedIn guest job cards. No login, no API key."""
    jobs: list[Job] = []
    for card in re.findall(r"<li>(.*?)</li>", html_text, re.S):
        title_m = re.search(r"base-search-card__title[^>]*>(.*?)</h3>", card, re.S)
        company_m = re.search(r"base-search-card__subtitle[^>]*>.*?<a[^>]*>(.*?)</a>", card, re.S)
        location_m = re.search(r"job-search-card__location[^>]*>(.*?)</span>", card, re.S)
        url_m = re.search(r'href="(https://[^"]*linkedin\.com/jobs/view/[^"]+)"', card)
        date_m = re.search(r'<time[^>]*datetime="([^"]+)"', card)
        if not (title_m and url_m):
            continue
        location = _strip_html(location_m.group(1)) if location_m else ""
        jobs.append(
            _job_from_dict(
                {
                    "title": _strip_html(title_m.group(1)),
                    "company": _strip_html(company_m.group(1)) if company_m else "",
                    "location": location,
                    "remote": "remote" in location.lower(),
                    "url": url_m.group(1),
                    "description": "",
                    "posted_at": date_m.group(1) if date_m else "",
                },
                "linkedin",
            )
        )
        if len(jobs) >= limit:
            break
    return jobs


class RemoteJobProvider:
    """Keyless, real job postings from LinkedIn, RemoteOK and Jobicy.

    LinkedIn's public guest search gives the most relevant social-media roles;
    RemoteOK and Jobicy broaden the pool.  No API keys are required.
    """

    name = "remote"

    def __init__(self, timeout: float = 40.0):
        self.timeout = timeout

    def search_jobs(self, queries: list[str], location: str = "", limit: int = 20) -> list[Job]:
        jobs: list[Job] = []
        # LinkedIn rate-limits rapid repeat searches, so make one cached request.
        query = (queries or ["social media manager"])[0]
        key = (query, location)
        cached = _LINKEDIN_CACHE.get(key)
        if cached and time.time() - cached[0] < 600:
            jobs.extend(cached[1])
        else:
            try:
                resp = httpx.get(
                    "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search",
                    params={"keywords": query, "location": location or "Remote", "start": 0},
                    headers={"User-Agent": UA},
                    timeout=self.timeout,
                )
                if resp.status_code == 200:
                    parsed = parse_linkedin_jobs(resp.text, limit=limit)
                    _LINKEDIN_CACHE[key] = (time.time(), parsed)
                    jobs.extend(parsed)
            except Exception:
                pass
        try:
            for item in _get_json("https://remoteok.com/api", timeout=self.timeout):
                if isinstance(item, dict) and item.get("position"):
                    jobs.append(self._from_remoteok(item))
        except Exception:
            pass
        try:
            for item in _get_json("https://www.arbeitnow.com/api/job-board-api", timeout=self.timeout).get("data", []):
                jobs.append(self._from_arbeitnow(item))
        except Exception:
            pass
        for tag in ("marketing", "copywriting"):
            try:
                data = _get_json(
                    "https://jobicy.com/api/v2/remote-jobs",
                    params={"count": max(5, limit), "tag": tag},
                    timeout=self.timeout,
                )
                for item in data.get("jobs", []):
                    jobs.append(self._from_jobicy(item))
            except Exception:
                continue
        seen: set[str] = set()
        out: list[Job] = []
        for job in jobs:
            job.ensure_hash()
            if job.hash in seen or not job.title:
                continue
            seen.add(job.hash)
            if job.source == "linkedin" or self._relevant(job):
                out.append(job)
        return out[:limit]

    @staticmethod
    def _relevant(job: Job) -> bool:
        return any(keyword in job.title.lower() for keyword in TITLE_KEYWORDS)

    def _from_remoteok(self, item: dict[str, Any]) -> Job:
        low, high = item.get("salary_min"), item.get("salary_max")
        salary = f"${low}-${high}" if low and high else (f"${low}+" if low else "")
        return _job_from_dict(
            {
                "title": item.get("position", ""),
                "company": item.get("company", ""),
                "location": item.get("location") or "Remote",
                "remote": True,
                "salary": salary,
                "url": item.get("url") or item.get("apply_url", ""),
                "description": _strip_html(item.get("description", ""))[:4000],
                "tags": item.get("tags", []) or [],
                "posted_at": item.get("date", ""),
            },
            "remoteok",
        )

    def _from_arbeitnow(self, item: dict[str, Any]) -> Job:
        return _job_from_dict(
            {
                "title": item.get("title", ""),
                "company": item.get("company_name", ""),
                "location": item.get("location", "") or ("Remote" if item.get("remote") else ""),
                "remote": item.get("remote"),
                "url": item.get("url", ""),
                "description": _strip_html(item.get("description", ""))[:4000],
                "tags": item.get("tags", []) or [],
                "posted_at": str(item.get("created_at", "")),
            },
            "arbeitnow",
        )

    def _from_remotive(self, item: dict[str, Any]) -> Job:
        return _job_from_dict(
            {
                "title": item.get("title", ""),
                "company": item.get("company_name", ""),
                "location": item.get("candidate_required_location", "Remote"),
                "remote": True,
                "salary": item.get("salary", "") or "",
                "url": item.get("url", ""),
                "description": _strip_html(item.get("description", ""))[:4000],
                "tags": item.get("tags", []) or [],
                "posted_at": item.get("publication_date", ""),
            },
            "remotive",
        )

    def _from_jobicy(self, item: dict[str, Any]) -> Job:
        salary = ""
        if item.get("annualSalaryMin") or item.get("annualSalaryMax"):
            currency = item.get("salaryCurrency", "USD")
            salary = f"{currency} {item.get('annualSalaryMin', '')}-{item.get('annualSalaryMax', '')}".strip("-")
        return _job_from_dict(
            {
                "title": item.get("jobTitle", ""),
                "company": item.get("companyName", ""),
                "location": item.get("jobGeo", "Remote"),
                "remote": True,
                "salary": salary,
                "url": item.get("url", ""),
                "description": _strip_html(item.get("jobExcerpt") or item.get("jobDescription", ""))[:4000],
                "tags": [t for t in (item.get("jobIndustry"), item.get("jobLevel")) if t],
                "posted_at": item.get("pubDate", ""),
            },
            "jobicy",
        )


def build_provider(settings: Settings, llm: LLMClient | None = None) -> JobProvider:
    provider = (settings.search_provider or "remote").lower()
    if provider == "demo":
        return DemoJobProvider()
    if provider == "file":
        path = settings.data_dir / "jobs_source.json"
        if path.exists():
            return FileJobProvider(path)
        return DemoJobProvider()
    if provider == "remote":
        return RemoteJobProvider()
    if provider == "tavily":
        if not settings.tavily_api_key:
            return RemoteJobProvider()
        return TavilyJobProvider(settings.tavily_api_key, llm)
    raise RuntimeError(f"Unknown search provider: {provider}")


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
        uniq.setdefault(job.ensure_hash(), job)
    added = ingest_jobs(repo, list(uniq.values()))
    return added, len(uniq)
