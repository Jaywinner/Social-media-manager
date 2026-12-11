"""Social media management: content planning, publishing and account handoff.

Publishing is intentionally conservative:

* The agent always produces a full content calendar with captions and hashtags.
* By default it does **not** publish: it files an approval task and, for any
  platform without a saved login, a login-handoff task.
* Real publishing uses Playwright with a ``storage_state`` JSON the human
  captured after logging in themselves.  The agent never sees a password.
* Account creation is always a human action.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol

from .config import Settings
from .human import HumanTaskService
from .llm import LLMClient
from .models import (
    ContentItem,
    ContentPlan,
    ContentStatus,
    Engagement,
    HumanTaskKind,
    PostLog,
    SocialAccount,
    utcnow,
)
from .storage import Repository
from .trends import TrendReport

PLAN_SYSTEM = """You are a senior social media manager building a content
calendar. Return ONLY JSON: {"theme": "...", "items": [ ... ]}. Each item:
{"date": "YYYY-MM-DD", "time": "HH:MM", "platform": "instagram|linkedin|x|
facebook|tiktok", "content_type": "post|story|reel|carousel|article",
"topic": "short topic", "caption": "ready-to-post caption following the brand
voice", "hashtags": ["tag1","tag2"], "media_hint": "what visual to use"}.
Rules: captions must be specific, on-brand and ready to post; 3-8 hashtags;
vary formats across the week; match the platforms requested; no placeholder
text like "[insert]".
"""


@dataclass
class PostResult:
    ok: bool
    status: str  # posted | dry_run | failed
    url: str = ""
    error: str = ""


class Poster(Protocol):
    def publish(self, account: SocialAccount, item: ContentItem) -> PostResult: ...


class DryRunPoster:
    """Logs what it would post without touching the network."""

    def publish(self, account: SocialAccount, item: ContentItem) -> PostResult:
        return PostResult(ok=True, status="dry_run", url=f"dry-run://{account.platform}/{item.id}")


class PlaywrightPoster:
    """Best-effort browser automation using a saved, human-authenticated session."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def publish(self, account: SocialAccount, item: ContentItem) -> PostResult:
        try:
            from playwright.sync_api import sync_playwright
        except Exception:
            return PostResult(ok=False, status="failed", error="playwright is not installed")

        state = account.storage_state_path
        if not state or not Path(state).exists():
            return PostResult(ok=False, status="failed", error="no saved login state for this account")

        cfg = self.settings.social_platforms.get(account.platform, {})
        selectors = cfg.get("selectors") or {}
        compose_url = cfg.get("compose_url") or cfg.get("home")
        caption_sel = selectors.get("caption")
        post_sel = selectors.get("post_button")
        if not (compose_url and caption_sel and post_sel):
            return PostResult(
                ok=False,
                status="failed",
                error=f"no posting selectors configured for {account.platform}",
            )

        caption = item.caption
        if item.hashtags:
            caption += "\n\n" + " ".join(f"#{h.lstrip('#')}" for h in item.hashtags)

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=self.settings.social_headless)
                context = browser.new_context(storage_state=state)
                page = context.new_page()
                page.goto(compose_url, wait_until="domcontentloaded", timeout=60_000)
                page.wait_for_timeout(1500)
                page.fill(caption_sel, caption)
                if item.media_hint and Path(item.media_hint).exists() and selectors.get("media_input"):
                    page.set_input_files(selectors["media_input"], item.media_hint)
                    page.wait_for_timeout(3000)
                page.click(post_sel)
                page.wait_for_timeout(4000)
                url = page.url
                context.storage_state(path=state)  # refresh cookies
                browser.close()
                return PostResult(ok=True, status="posted", url=url)
        except Exception as exc:  # pragma: no cover - network/browser path
            return PostResult(ok=False, status="failed", error=str(exc))


def build_poster(settings: Settings) -> Poster:
    return PlaywrightPoster(settings) if settings.auto_post else DryRunPoster()


# ---------------------------------------------------------------------------
# Account handoff
# ---------------------------------------------------------------------------
def save_storage_state(settings: Settings, platform: str, source_json_path: str | Path) -> Path:
    """Validate and store a Playwright ``storage_state`` JSON captured by the human."""
    src = Path(source_json_path)
    data = json.loads(src.read_text())
    if not isinstance(data, dict) or "cookies" not in data:
        raise ValueError("Not a valid Playwright storage_state file (missing 'cookies').")
    settings.storage_states_dir.mkdir(parents=True, exist_ok=True)
    dest = settings.storage_states_dir / f"{platform}.json"
    shutil.copyfile(src, dest)
    return dest


def connect_account(
    repo: Repository,
    engagement: Engagement,
    platform: str,
    *,
    storage_state_path: str = "",
    handle: str = "",
    url: str = "",
) -> SocialAccount:
    acct = engagement.account_for(platform)
    if acct is None:
        acct = SocialAccount(platform=platform)
        engagement.accounts.append(acct)
    if storage_state_path:
        acct.storage_state_path = storage_state_path
    if handle:
        acct.handle = handle
    if url:
        acct.url = url
    acct.connected = bool(acct.storage_state_path and Path(acct.storage_state_path).exists())
    repo.update_engagement(engagement)
    return acct


def capture_login_interactive(settings: Settings, platform: str, out_path: str | Path | None = None) -> Path:
    """Open a headed browser for a human to log in, then save the session.

    Requires a desktop display and interactive stdin.  On a headless server,
    capture the session on your own machine and upload the JSON instead.
    """
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("playwright is not installed") from exc

    home = settings.social_platforms.get(platform, {}).get("home", f"https://www.{platform}.com/")
    out = Path(out_path) if out_path else settings.storage_states_dir / f"{platform}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:  # pragma: no cover - interactive path
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(home, wait_until="domcontentloaded")
        print(f"\nA browser window opened at {home}.")
        print("Log in as yourself, then return here and press Enter to save the session.")
        input("Press Enter when logged in... ")
        context.storage_state(path=str(out))
        browser.close()
    return out


# ---------------------------------------------------------------------------
# Content planning
# ---------------------------------------------------------------------------
def _next_monday() -> date:
    today = date.today()
    return today + timedelta(days=(7 - today.weekday()) % 7 or 7)


def plan_week(
    llm: LLMClient,
    engagement: Engagement,
    *,
    week_start: str | None = None,
    days: int = 7,
    per_day: int = 1,
    trend_report: TrendReport | None = None,
) -> ContentPlan:
    start = week_start or _next_monday().isoformat()
    platforms = engagement.platforms or ["instagram", "linkedin"]
    trend_text = trend_report.to_markdown() if trend_report else "(none provided)"
    user = (
        f"Client: {engagement.company}\nRole: {engagement.role_title}\n"
        f"Platforms: {', '.join(platforms)}\nAudience: {engagement.audience}\nTone: {engagement.tone}\n"
        f"Goals: {', '.join(engagement.goals)}\nBrand brief:\n{engagement.brand_brief}\n\n"
        f"Trend brief:\n{trend_text}\n\n"
        f"Build a {days}-day calendar starting {start} with {per_day} post(s) per day. "
        f"Distribute across these platforms: {', '.join(platforms)}."
    )
    try:
        data = llm.complete_json(PLAN_SYSTEM, user, temperature=0.6, max_tokens=3000)
    except Exception:
        data = {}

    theme = ""
    raw_items: list = []
    if isinstance(data, dict):
        theme = str(data.get("theme", ""))
        raw_items = data.get("items", []) or []
    elif isinstance(data, list):
        raw_items = data

    items: list[ContentItem] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        try:
            items.append(ContentItem.model_validate(raw))
        except Exception:
            continue

    return ContentPlan(engagement_id=engagement.id, week_start=start, theme=theme, items=items)


def plan_preview(plan: ContentPlan) -> str:
    lines = [f"Content plan for week of {plan.week_start}" + (f" — {plan.theme}" if plan.theme else ""), ""]
    for item in plan.items:
        tags = " ".join(f"#{h.lstrip('#')}" for h in item.hashtags)
        lines.append(f"- [{item.date} {item.time}] {item.platform} ({item.content_type}): {item.topic}")
        if item.caption:
            lines.append(f"    {item.caption[:160]}")
        if tags:
            lines.append(f"    {tags}")
    return "\n".join(lines)


def request_publish_approval(human: HumanTaskService, engagement: Engagement, plan: ContentPlan) -> str:
    existing = human.find_open(related_type="content_plan", related_id=plan.id)
    if existing is not None:
        return existing.id
    task = human.create(
        kind=HumanTaskKind.APPROVAL,
        title=f"Approve {len(plan.items)} posts for {engagement.company}",
        detail="Review the content calendar and approve to publish.",
        payload={"plan_id": plan.id, "engagement_id": engagement.id, "preview": plan_preview(plan)},
        related_type="content_plan",
        related_id=plan.id,
    )
    return task.id


def publish_plan(
    repo: Repository,
    engagement: Engagement,
    plan: ContentPlan,
    poster: Poster,
    human: HumanTaskService,
) -> list[PostLog]:
    """Publish every item whose platform has a connected account."""
    logs: list[PostLog] = []
    for item in plan.items:
        if getattr(item.status, "value", item.status) == ContentStatus.POSTED.value:
            continue
        account = engagement.account_for(item.platform)
        if account is None or not account.connected:
            item.status = ContentStatus.SKIPPED
            item.error = "account not connected"
            existing = human.find_open(
                kind=HumanTaskKind.LOGIN_HANDOFF.value,
                payload_match={"engagement_id": engagement.id, "platform": item.platform},
            )
            if existing is None:
                human.create(
                    kind=HumanTaskKind.LOGIN_HANDOFF,
                    title=f"Log in to {item.platform} for {engagement.company}",
                    detail=(
                        f"Connect the {item.platform} account so the agent can publish. "
                        "Log in yourself, export the Playwright storage_state JSON, and attach it "
                        f"with: freelancer social connect {engagement.id} --platform {item.platform} --state PATH"
                    ),
                    payload={"engagement_id": engagement.id, "platform": item.platform},
                    related_type="engagement",
                    related_id=engagement.id,
                )
            continue
        result = poster.publish(account, item)
        log = PostLog(
            engagement_id=engagement.id,
            platform=item.platform,
            content_item_id=item.id,
            status=result.status,
            url=result.url,
            posted_at=utcnow() if result.ok else "",
            error=result.error,
        )
        repo.add_post_log(log)
        logs.append(log)
        item.status = ContentStatus.POSTED if result.ok else ContentStatus.FAILED
        item.post_url = result.url
        item.error = result.error
    plan.status = "published" if any(log.status in {"posted", "dry_run"} for log in logs) else "draft"
    repo.update_content_plan(plan)
    return logs
