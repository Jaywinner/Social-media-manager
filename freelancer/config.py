"""Configuration for the freelance agent.

Settings come from (in order of precedence): environment variables, an
optional ``config.yaml`` at the project root, then built-in defaults.

Secrets are never written to disk by this module; only read from the
environment.  See ``.env.example`` for the full list of supported variables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:  # PyYAML is a hard dependency, but keep a graceful fallback.
    import yaml
except Exception:  # pragma: no cover - yaml is a declared dependency
    yaml = None  # type: ignore[assignment]


def _truthy(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "y"}


def _project_root() -> Path:
    return Path(os.environ.get("FREELANCER_ROOT", Path(__file__).resolve().parent.parent))


@dataclass
class Settings:
    """Runtime configuration for the freelance agent."""

    root: Path = field(default_factory=_project_root)
    data_dir: Path = field(default_factory=lambda: _project_root() / "data")
    persona_dir: Path = field(default_factory=lambda: _project_root() / "persona")
    skills_dir: Path = field(default_factory=lambda: _project_root() / "skills")

    # LLM (OpenAI-compatible endpoint).
    llm_model: str = "openhands_Default"
    llm_api_key: str | None = None
    llm_base_url: str | None = None

    # Job search.
    search_provider: str = "tavily"
    tavily_api_key: str | None = None
    job_search_queries: list[str] = field(
        default_factory=lambda: [
            "social media manager remote freelance",
            "social media manager contract remote",
            "content strategist social media freelance",
        ]
    )

    # Email.
    email_address: str = ""
    email_sender_name: str = ""
    email_delivery: str = "file"  # "file" or "smtp"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str | None = None
    smtp_tls: bool = True
    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str | None = None
    imap_folder: str = "INBOX"

    # Social media.
    social_headless: bool = True
    social_platforms: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            "instagram": {"home": "https://www.instagram.com/"},
            "linkedin": {"home": "https://www.linkedin.com/feed/"},
            "x": {"home": "https://x.com/home"},
            "facebook": {"home": "https://www.facebook.com/"},
            "tiktok": {"home": "https://www.tiktok.com/"},
        }
    )

    # Guardrails.  Both default to *off* so the agent never takes an
    # irreversible external action without a human in the loop.
    auto_submit_applications: bool = False
    auto_post: bool = False
    auto_reply_emails: bool = False
    require_human_login: bool = True

    # Alerts for human-in-the-loop tasks.
    alert_webhook_url: str | None = None
    alert_email_to: str = ""

    # Agent runtime.
    max_agent_iterations: int = 80
    agent_model: str | None = None

    # ----- derived paths -------------------------------------------------
    @property
    def db_path(self) -> Path:
        return self.data_dir / "freelancer.db"

    @property
    def generated_dir(self) -> Path:
        return self.data_dir / "generated"

    @property
    def outbox_dir(self) -> Path:
        return self.data_dir / "outbox"

    @property
    def inbox_dir(self) -> Path:
        return self.data_dir / "inbox"

    @property
    def storage_states_dir(self) -> Path:
        return self.data_dir / "browser_states"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.generated_dir,
            self.outbox_dir,
            self.inbox_dir,
            self.storage_states_dir,
            self.logs_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    # ----- loading -------------------------------------------------------
    @classmethod
    def load(cls, root: str | Path | None = None) -> "Settings":
        root_path = Path(root).resolve() if root else _project_root()
        file_cfg: dict[str, Any] = {}
        cfg_file = root_path / "config.yaml"
        if cfg_file.exists() and yaml is not None:
            file_cfg = yaml.safe_load(cfg_file.read_text()) or {}

        env = os.environ

        s = cls(root=root_path)
        s.data_dir = Path(env.get("FREELANCER_DATA_DIR", file_cfg.get("data_dir", root_path / "data")))
        s.persona_dir = Path(env.get("FREELANCER_PERSONA_DIR", file_cfg.get("persona_dir", root_path / "persona")))
        s.skills_dir = Path(env.get("FREELANCER_SKILLS_DIR", file_cfg.get("skills_dir", root_path / "skills")))

        # LLM: support explicit keys, OpenAI-style aliases, and the local
        # OpenHands agent-server (used in this environment for demos).
        s.llm_model = str(
            env.get("LLM_MODEL")
            or env.get("OPENAI_MODEL")
            or file_cfg.get("llm_model")
            or ("openhands_Default" if os.environ.get("SESSION_API_KEY") else "gpt-4o-mini")
        )
        s.llm_api_key = env.get("LLM_API_KEY") or env.get("OPENAI_API_KEY") or file_cfg.get("llm_api_key")
        s.llm_base_url = env.get("LLM_BASE_URL") or env.get("OPENAI_BASE_URL") or file_cfg.get("llm_base_url")
        if not s.llm_api_key and env.get("SESSION_API_KEY") and env.get("OH_INTERNAL_SERVER_URL"):
            s.llm_api_key = env["SESSION_API_KEY"]
            s.llm_base_url = f"{env['OH_INTERNAL_SERVER_URL'].rstrip('/')}/v1"
            s.llm_model = env.get("LLM_MODEL", "openhands_Default")

        s.search_provider = str(env.get("SEARCH_PROVIDER", file_cfg.get("search_provider", "tavily")))
        s.tavily_api_key = env.get("TAVILY_API_KEY") or file_cfg.get("tavily_api_key")
        queries = env.get("JOB_SEARCH_QUERIES") or file_cfg.get("job_search_queries")
        if isinstance(queries, str):
            s.job_search_queries = [q.strip() for q in queries.split("|") if q.strip()]
        elif isinstance(queries, list):
            s.job_search_queries = queries

        s.email_address = str(env.get("EMAIL_ADDRESS", file_cfg.get("email_address", "")))
        s.email_sender_name = str(env.get("EMAIL_SENDER_NAME", file_cfg.get("email_sender_name", "")))
        s.email_delivery = str(env.get("EMAIL_DELIVERY", file_cfg.get("email_delivery", "file")))
        s.smtp_host = str(env.get("SMTP_HOST", file_cfg.get("smtp_host", "")))
        s.smtp_port = int(env.get("SMTP_PORT", file_cfg.get("smtp_port", 587)))
        s.smtp_user = str(env.get("SMTP_USER", file_cfg.get("smtp_user", "")))
        s.smtp_password = env.get("SMTP_PASSWORD") or file_cfg.get("smtp_password")
        s.smtp_tls = _truthy(env.get("SMTP_TLS"), bool(file_cfg.get("smtp_tls", True)))
        s.imap_host = str(env.get("IMAP_HOST", file_cfg.get("imap_host", "")))
        s.imap_port = int(env.get("IMAP_PORT", file_cfg.get("imap_port", 993)))
        s.imap_user = str(env.get("IMAP_USER", file_cfg.get("imap_user", "")))
        s.imap_password = env.get("IMAP_PASSWORD") or file_cfg.get("imap_password")
        s.imap_folder = str(env.get("IMAP_FOLDER", file_cfg.get("imap_folder", "INBOX")))

        s.social_headless = _truthy(env.get("SOCIAL_HEADLESS"), bool(file_cfg.get("social_headless", True)))
        if isinstance(file_cfg.get("social_platforms"), dict):
            s.social_platforms = file_cfg["social_platforms"]

        s.auto_submit_applications = _truthy(
            env.get("AUTO_SUBMIT_APPLICATIONS"), bool(file_cfg.get("auto_submit_applications", False))
        )
        s.auto_post = _truthy(env.get("AUTO_POST"), bool(file_cfg.get("auto_post", False)))
        s.auto_reply_emails = _truthy(
            env.get("AUTO_REPLY_EMAILS"), bool(file_cfg.get("auto_reply_emails", False))
        )
        s.require_human_login = _truthy(
            env.get("REQUIRE_HUMAN_LOGIN"), bool(file_cfg.get("require_human_login", True))
        )

        s.alert_webhook_url = env.get("ALERT_WEBHOOK_URL") or file_cfg.get("alert_webhook_url")
        s.alert_email_to = str(env.get("ALERT_EMAIL_TO", file_cfg.get("alert_email_to", "")))

        s.max_agent_iterations = int(env.get("MAX_AGENT_ITERATIONS", file_cfg.get("max_agent_iterations", 80)))
        s.agent_model = env.get("AGENT_MODEL") or file_cfg.get("agent_model")

        return s

    def redacted(self) -> dict[str, Any]:
        """Return a JSON-safe view of settings with secrets masked."""
        secret_keys = {
            "llm_api_key",
            "tavily_api_key",
            "smtp_password",
            "imap_password",
        }
        out: dict[str, Any] = {}
        for key, value in self.__dict__.items():
            if isinstance(value, Path):
                out[key] = str(value)
            elif key in secret_keys:
                out[key] = "***" if value else None
            else:
                out[key] = value
        return out
