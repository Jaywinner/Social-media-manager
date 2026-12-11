"""Paid-ads assistance.

Creating ad accounts and funding campaigns is always a human action (platforms
require identity, billing and policy acceptance).  The agent prepares the brief,
deep links the human to the right Ads Manager, and tracks the task.
"""

from __future__ import annotations

from typing import Any

from .human import HumanTaskService
from .models import Engagement, HumanTaskKind

ADS_MANAGERS: dict[str, dict[str, Any]] = {
    "meta": {
        "label": "Meta Ads Manager",
        "url": "https://adsmanager.facebook.com/",
        "platforms": ["facebook", "instagram", "meta_business"],
    },
    "linkedin": {
        "label": "LinkedIn Campaign Manager",
        "url": "https://www.linkedin.com/campaignmanager/",
        "platforms": ["linkedin"],
    },
    "tiktok": {
        "label": "TikTok Ads Manager",
        "url": "https://ads.tiktok.com/",
        "platforms": ["tiktok"],
    },
    "pinterest": {
        "label": "Pinterest Ads",
        "url": "https://ads.pinterest.com/",
        "platforms": ["pinterest"],
    },
    "x": {
        "label": "X Ads",
        "url": "https://ads.x.com/",
        "platforms": ["x"],
    },
    "google": {
        "label": "Google Ads",
        "url": "https://ads.google.com/",
        "platforms": ["youtube"],
    },
}


def manager_for_platform(platform: str) -> dict[str, Any]:
    for key, manager in ADS_MANAGERS.items():
        if platform in manager["platforms"]:
            return {"key": key, **manager}
    return {"key": "meta", **ADS_MANAGERS["meta"]}


def build_ad_brief(
    engagement: Engagement,
    *,
    objective: str = "awareness",
    budget: str = "",
    duration: str = "14 days",
    audience: str = "",
    notes: str = "",
    platforms: list[str] | None = None,
) -> dict[str, Any]:
    platforms = platforms or engagement.platforms or ["instagram"]
    manager = manager_for_platform(platforms[0])
    audience = audience or engagement.audience or "Lookalike of existing customers"
    return {
        "campaign_name": f"{engagement.company} — {objective.title()} — {duration}",
        "objective": objective,
        "budget": budget or "Set a daily budget you are comfortable testing with",
        "duration": duration,
        "audience": audience,
        "platforms": platforms,
        "manager": manager,
        "creative": {
            "formats": ["single image", "carousel", "short video"],
            "hook": (engagement.brand_brief or "Lead with the customer's problem, not the product.")[:280],
            "tone": engagement.tone or "clear, warm, specific",
        },
        "kpis": ["CTR", "CPC", "cost per landing-page view", "conversions"],
        "notes": notes,
        "human_steps": [
            "Confirm billing and ad-account access.",
            "Accept the platform's ad policies.",
            "Review the audience and budget.",
            "Launch, then share the campaign link with the agent for reporting.",
        ],
    }


def create_ads_task(
    human: HumanTaskService,
    engagement: Engagement,
    brief: dict[str, Any],
) -> str:
    manager = brief.get("manager", {})
    existing = human.find_open(
        kind=HumanTaskKind.ADS_SETUP.value,
        payload_match={"engagement_id": engagement.id, "manager": manager.get("key", "meta")},
    )
    if existing is not None:
        return existing.id
    task = human.create(
        kind=HumanTaskKind.ADS_SETUP,
        title=f"Set up ads for {engagement.company}",
        detail=(
            f"Open {manager.get('label', 'Ads Manager')} and launch the prepared campaign. "
            "Billing and policy acceptance must be done by you."
        ),
        payload={
            "engagement_id": engagement.id,
            "manager": manager.get("key", "meta"),
            "url": manager.get("url", ""),
            "brief": brief,
        },
        related_type="engagement",
        related_id=engagement.id,
        priority="high",
    )
    return task.id
