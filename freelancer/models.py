"""Domain models for the freelance agent.

All models are pydantic v2 models.  They are persisted by
:mod:`freelancer.storage` as JSON blobs with a few indexed columns.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:12]
    return f"{prefix}_{raw}" if prefix else raw


def slugify(text: str, max_len: int = 60) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:max_len].strip("-") or "item"


def content_hash(*parts: str) -> str:
    normalized = "|".join(re.sub(r"\s+", " ", (p or "")).strip().lower() for p in parts)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]


def canonical_url(url: str) -> str:
    """Drop query/fragment and trailing slash so tracking params do not change identity."""
    return re.sub(r"[?#].*$", "", (url or "").strip()).rstrip("/")


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore", use_enum_values=True)

    id: str = Field(default_factory=lambda: new_id())
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

    def touch(self) -> None:
        self.updated_at = utcnow()


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------
class JobStatus(str, Enum):
    NEW = "new"
    SHORTLISTED = "shortlisted"
    APPLIED = "applied"
    INTERVIEWING = "interviewing"
    OFFER = "offer"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class ApplicationStatus(str, Enum):
    DRAFT = "draft"
    AWAITING_HUMAN = "awaiting_human"
    SUBMITTED = "submitted"
    ACKNOWLEDGED = "acknowledged"
    INTERVIEW = "interview"
    OFFER = "offer"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


class HumanTaskKind(str, Enum):
    LOGIN_HANDOFF = "login_handoff"
    APPROVAL = "approval"
    MISSING_INFO = "missing_info"
    CAPTCHA = "captcha"
    ACCOUNT_CREATION = "account_creation"
    REVIEW = "review"
    MANUAL_APPLY = "manual_apply"
    ADS_SETUP = "ads_setup"
    OTHER = "other"


class HumanTaskStatus(str, Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    CANCELLED = "cancelled"


class EngagementStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


class ContentStatus(str, Enum):
    PLANNED = "planned"
    APPROVED = "approved"
    SCHEDULED = "scheduled"
    POSTED = "posted"
    FAILED = "failed"
    SKIPPED = "skipped"


class EmailClassification(str, Enum):
    UNKNOWN = "unknown"
    RECRUITER_REPLY = "recruiter_reply"
    INTERVIEW_INVITE = "interview_invite"
    OFFER = "offer"
    REJECTION = "rejection"
    JOB_ALERT = "job_alert"
    CLIENT_REQUEST = "client_request"
    SPAM = "spam"
    OTHER = "other"


# ---------------------------------------------------------------------------
# Job & application
# ---------------------------------------------------------------------------
class Job(_Base):
    title: str
    company: str = ""
    location: str = ""
    remote: bool | None = None
    salary: str = ""
    url: str = ""
    source: str = ""
    description: str = ""
    requirements: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    posted_at: str = ""
    found_at: str = Field(default_factory=utcnow)
    status: JobStatus = JobStatus.NEW
    hash: str = ""

    def ensure_hash(self) -> str:
        if not self.hash:
            self.hash = content_hash(
                self.company, self.title, canonical_url(self.url) or self.location
            )
        return self.hash


class Application(_Base):
    job_id: str
    channel: str = "email"
    recipient: str = ""
    cv_path: str = ""
    cover_letter: str = ""
    status: ApplicationStatus = ApplicationStatus.DRAFT
    submitted_at: str = ""
    notes: str = ""
    human_task_id: str = ""
    # Free-form package produced by the tailoring step (subject, body, files).
    package: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Human-in-the-loop
# ---------------------------------------------------------------------------
class HumanTask(_Base):
    kind: HumanTaskKind = HumanTaskKind.OTHER
    title: str
    detail: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    status: HumanTaskStatus = HumanTaskStatus.OPEN
    priority: str = "normal"  # low | normal | high
    related_type: str = ""
    related_id: str = ""
    resolution: dict[str, Any] = Field(default_factory=dict)
    resolved_at: str = ""

    def resolve(self, resolution: dict[str, Any] | None = None) -> None:
        self.status = HumanTaskStatus.RESOLVED
        self.resolution = resolution or {}
        self.resolved_at = utcnow()
        self.touch()


# ---------------------------------------------------------------------------
# Engagement (a job the agent has won and is now executing)
# ---------------------------------------------------------------------------
class SocialAccount(BaseModel):
    model_config = ConfigDict(extra="ignore")

    platform: str
    handle: str = ""
    display_name: str = ""
    avatar_url: str = ""
    url: str = ""
    # Path to a Playwright storage_state JSON captured after a human login.
    storage_state_path: str = ""
    connected: bool = False
    status: str = ""  # e.g. "session saved", "expired"
    last_checked: str = ""
    login_session_id: str = ""
    notes: str = ""


class Engagement(_Base):
    company: str
    role_title: str = "Social Media Manager"
    job_id: str = ""
    contact_name: str = ""
    contact_email: str = ""
    status: EngagementStatus = EngagementStatus.ACTIVE
    platforms: list[str] = Field(default_factory=list)
    accounts: list[SocialAccount] = Field(default_factory=list)
    brand_brief: str = ""
    goals: list[str] = Field(default_factory=list)
    audience: str = ""
    tone: str = ""
    start_date: str = ""
    notes: str = ""
    # Brand kit for generated visuals: colors, fonts, logo path, handle.
    brand: dict[str, Any] = Field(default_factory=dict)

    def account_for(self, platform: str) -> SocialAccount | None:
        for acct in self.accounts:
            if acct.platform == platform:
                return acct
        return None


class ContentItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(default_factory=lambda: new_id("ci"))
    date: str = ""  # YYYY-MM-DD
    time: str = ""  # HH:MM (local to the account)
    platform: str = ""
    content_type: str = "post"  # post | story | reel | carousel | article
    topic: str = ""
    caption: str = ""
    hashtags: list[str] = Field(default_factory=list)
    media_hint: str = ""
    image_path: str = ""
    design_path: str = ""
    link: str = ""
    status: ContentStatus = ContentStatus.PLANNED
    post_url: str = ""
    error: str = ""


class ContentPlan(_Base):
    engagement_id: str
    week_start: str = ""
    theme: str = ""
    status: str = "draft"
    items: list[ContentItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------
class EmailMessage(_Base):
    uid: str = ""
    folder: str = "INBOX"
    from_addr: str = ""
    to_addr: str = ""
    subject: str = ""
    date: str = ""
    body: str = ""
    thread_id: str = ""
    classification: EmailClassification = EmailClassification.UNKNOWN
    handled: bool = False
    related_application: str = ""
    draft_reply: str = ""
    sent_reply: bool = False


class PostLog(_Base):
    engagement_id: str
    platform: str
    content_item_id: str = ""
    status: str = "dry_run"  # dry_run | posted | failed | manual
    url: str = ""
    posted_at: str = ""
    error: str = ""
    screenshot: str = ""
