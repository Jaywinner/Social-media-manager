import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from freelancer.config import Settings  # noqa: E402
from freelancer.llm import FakeLLMClient  # noqa: E402
from freelancer.services import Services  # noqa: E402
from freelancer.storage import Repository  # noqa: E402
from freelancer.websearch import NullWebSearch  # noqa: E402


@pytest.fixture
def settings(tmp_path):
    s = Settings.load(root=PROJECT_ROOT)
    s.data_dir = tmp_path / "data"
    s.persona_dir = PROJECT_ROOT / "persona"
    s.skills_dir = PROJECT_ROOT / "skills"
    s.email_delivery = "file"
    s.search_provider = "demo"
    s.auto_submit_applications = False
    s.auto_post = False
    s.auto_reply_emails = False
    s.alert_email_to = ""
    s.alert_webhook_url = None
    s.llm_api_key = "test-key"
    s.llm_base_url = "http://127.0.0.1:1/v1"
    s.llm_model = "gpt-4o-mini"
    s.ensure_dirs()
    return s


@pytest.fixture
def repo(settings):
    return Repository(settings.db_path)


@pytest.fixture
def svc(settings):
    s = Services(settings)
    s.set_web_search(NullWebSearch())
    return s


@pytest.fixture
def fake_llm_factory():
    return FakeLLMClient


def route_llm(system: str, user: str) -> str:
    """A fake responder that answers each toolkit task appropriately."""
    if "expert CV writer" in system:
        return "# Maya Okonkwo\n\n## Summary\nTailored for the role.\n\n## Core skills\n- Social media strategy\n"
    if "cover letters" in system:
        return "Hi there,\n\nI would love to help. Best,\nMaya"
    if "content" in system and "calendar" in system:
        return (
            '{"theme":"Growth","items":['
            '{"date":"2026-01-05","time":"09:00","platform":"instagram","content_type":"reel",'
            '"topic":"Hook test","caption":"Try this hook","hashtags":["social","growth"],"media_hint":"short video"},'
            '{"date":"2026-01-06","time":"12:00","platform":"linkedin","content_type":"post",'
            '"topic":"Case study","caption":"How we grew 3k to 48k","hashtags":["b2b","linkedin"],"media_hint":"graphic"}'
            "]}"
        )
    if "triage" in system:
        return (
            '{"classification":"interview_invite","needs_reply":true,'
            '"draft_reply":"Thanks, I would be glad to interview. What times work?",'
            '"summary":"Interview invitation"}'
        )
    if "trend brief" in system or "social media strategist" in system:
        return (
            '{"summary":"Short video and founder-led content are winning.",'
            '"opportunities":["Post 3 reels per week","Repurpose LinkedIn posts"],'
            '"content_ideas":["Behind the scenes reel","Founder POV post"]}'
        )
    return "{}"
