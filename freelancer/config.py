"""Configuration for the freelance agent.

Precedence (highest first):
1. Environment variables
2. ``data/settings.json`` written by the in-app Settings page (0600)
3. ``config.yaml`` at the project root
4. Built-in defaults

Secrets are never logged.  The runtime settings file is gitignored and written
with owner-only permissions; on Render prefer environment variables.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:  # PyYAML is a hard dependency, but keep a graceful fallback.
    import yaml
except Exception:  # pragma: no cover - yaml is a declared dependency
    yaml = None  # type: ignore[assignment]


def _truthy(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y"}


def _project_root() -> Path:
    return Path(os.environ.get("FREELANCER_ROOT", Path(__file__).resolve().parent.parent))


def _load_json(path: Path) -> dict[str, Any]:
    try:
        if path.exists():
            data = json.loads(path.read_text())
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


DEFAULT_PLATFORMS: dict[str, dict[str, Any]] = {
    "linkedin": {
        "label": "LinkedIn", "login_url": "https://www.linkedin.com/login",
        "home_url": "https://www.linkedin.com/feed/", "cookies": ["li_at"],
        "color": "#0A66C2", "glyph": "in",
    },
    "x": {
        "label": "X (Twitter)", "login_url": "https://x.com/i/flow/login",
        "home_url": "https://x.com/home", "cookies": ["auth_token"],
        "color": "#111111", "glyph": "𝕏",
    },
    "facebook": {
        "label": "Facebook", "login_url": "https://www.facebook.com/login",
        "home_url": "https://www.facebook.com/", "cookies": ["c_user"],
        "color": "#1877F2", "glyph": "f",
    },
    "instagram": {
        "label": "Instagram", "login_url": "https://www.instagram.com/accounts/login/",
        "home_url": "https://www.instagram.com/", "cookies": ["sessionid"],
        "color": "#E1306C", "glyph": "◎",
    },
    "tiktok": {
        "label": "TikTok", "login_url": "https://www.tiktok.com/login",
        "home_url": "https://www.tiktok.com/foryou", "cookies": ["sessionid", "sid_tt"],
        "color": "#111111", "glyph": "♪",
    },
    "pinterest": {
        "label": "Pinterest", "login_url": "https://www.pinterest.com/login/",
        "home_url": "https://www.pinterest.com/", "cookies": ["_auth"],
        "color": "#E60023", "glyph": "P",
    },
    "youtube": {
        "label": "YouTube", "login_url": "https://accounts.google.com/ServiceLogin?service=youtube",
        "home_url": "https://www.youtube.com/", "cookies": ["SAPISID", "SID"],
        "color": "#FF0000", "glyph": "▶",
    },
    "meta_business": {
        "label": "Meta Business Suite", "login_url": "https://business.facebook.com/",
        "home_url": "https://business.facebook.com/latest/home", "cookies": ["c_user"],
        "color": "#0866FF", "glyph": "∞",
    },
}


@dataclass
class Settings:
    """Runtime configuration for the freelance agent."""

    root: Path = field(default_factory=_project_root)
    data_dir: Path = field(default_factory=lambda: _project_root() / "data")
    persona_dir: Path = field(default_factory=lambda: _project_root() / "persona")
    skills_dir: Path = field(default_factory=lambda: _project_root() / "skills")

    # LLM (OpenAI-compatible endpoint).
    llm_model: str = "gpt-4o-mini"
    llm_api_key: str | None = None
    llm_base_url: str | None = None

    # Job search.  "remote" uses keyless Remotive/Jobicy feeds.
    search_provider: str = "remote"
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
    email_delivery: str = "smtp"  # "smtp" or "file"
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

    # Browser automation (real account login + posting).
    social_headless: bool = False
    browser_headless: bool = False
    browser_executable: str | None = None
    login_timeout_seconds: int = 300
    social_platforms: dict[str, dict[str, Any]] = field(default_factory=lambda: dict(DEFAULT_PLATFORMS))

    # Web app / auth.
    app_username: str = "admin"
    app_password: str | None = None
    public_base_url: str = ""
    novnc_path: str = "/usr/share/novnc"
    vnc_ws_url: str = "ws://127.0.0.1:6080/websockify"
    cors_origins: str = ""

    # Guardrails.  All default to *off* so the agent never takes an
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
    def profile_path(self) -> Path:
        """Live profile in the data dir; the repo copy is only a sample fallback."""
        live = self.data_dir / "profile.yaml"
        return live if live.exists() else self.persona_dir / "profile.yaml"

    @property
    def generated_dir(self) -> Path:
        return self.data_dir / "generated"

    @property
    def designs_dir(self) -> Path:
        return self.data_dir / "designs"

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

    @property
    def runtime_settings_path(self) -> Path:
        return self.data_dir / "settings.json"

    @property
    def onboarding_path(self) -> Path:
        return self.data_dir / "onboarding.json"

    @property
    def auth_enabled(self) -> bool:
        return bool(self.app_password)

    @property
    def on_render(self) -> bool:
        return bool(os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_URL"))

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.generated_dir,
            self.designs_dir,
            self.outbox_dir,
            self.inbox_dir,
            self.storage_states_dir,
            self.logs_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    # ----- onboarding ----------------------------------------------------
    def onboarding(self) -> dict[str, Any]:
        return _load_json(self.onboarding_path)

    def set_onboarding(self, updates: dict[str, Any]) -> None:
        self.ensure_dirs()
        data = self.onboarding()
        data.update(updates)
        self.onboarding_path.write_text(json.dumps(data, indent=2))

    # ----- runtime settings ----------------------------------------------
    def save_runtime(self, updates: dict[str, Any]) -> None:
        """Persist UI-entered settings (secrets included) with 0600 perms."""
        self.ensure_dirs()
        current = _load_json(self.runtime_settings_path)
        for key, value in updates.items():
            if value is None or value == "":
                current.pop(key, None)
            else:
                current[key] = value
        path = self.runtime_settings_path
        path.write_text(json.dumps(current, indent=2))
        try:
            os.chmod(path, 0o600)
        except OSError:  # pragma: no cover - best effort
            pass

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
        s.data_dir = Path(
            env.get("FREELANCER_DATA_DIR") or env.get("DATA_DIR") or file_cfg.get("data_dir", root_path / "data")
        )
        runtime = _load_json(s.data_dir / "settings.json")

        def pick(env_key: str, rt_key: str, file_key: str, default: Any) -> Any:
            if env.get(env_key) not in (None, ""):
                return env[env_key]
            if runtime.get(rt_key) not in (None, ""):
                return runtime[rt_key]
            if file_cfg.get(file_key) not in (None, ""):
                return file_cfg[file_key]
            return default

        s.persona_dir = Path(pick("FREELANCER_PERSONA_DIR", "persona_dir", "persona_dir", root_path / "persona"))
        s.skills_dir = Path(pick("FREELANCER_SKILLS_DIR", "skills_dir", "skills_dir", root_path / "skills"))

        s.llm_model = str(pick("LLM_MODEL", "llm_model", "llm_model",
                               "openhands_Default" if env.get("SESSION_API_KEY") else "gpt-4o-mini"))
        if env.get("OPENAI_MODEL") and not env.get("LLM_MODEL"):
            s.llm_model = env["OPENAI_MODEL"]
        s.llm_api_key = pick("LLM_API_KEY", "llm_api_key", "llm_api_key", None) or env.get("OPENAI_API_KEY")
        s.llm_base_url = pick("LLM_BASE_URL", "llm_base_url", "llm_base_url", None) or env.get("OPENAI_BASE_URL")
        if not s.llm_api_key and env.get("SESSION_API_KEY") and env.get("OH_INTERNAL_SERVER_URL"):
            s.llm_api_key = env["SESSION_API_KEY"]
            s.llm_base_url = f"{env['OH_INTERNAL_SERVER_URL'].rstrip('/')}/v1"
            s.llm_model = env.get("LLM_MODEL", "openhands_Default")

        s.search_provider = str(pick("SEARCH_PROVIDER", "search_provider", "search_provider", "remote"))
        s.tavily_api_key = pick("TAVILY_API_KEY", "tavily_api_key", "tavily_api_key", None)
        queries = pick("JOB_SEARCH_QUERIES", "job_search_queries", "job_search_queries", None)
        if isinstance(queries, str):
            s.job_search_queries = [q.strip() for q in queries.split("|") if q.strip()]
        elif isinstance(queries, list):
            s.job_search_queries = queries

        s.email_address = str(pick("EMAIL_ADDRESS", "email_address", "email_address", ""))
        s.email_sender_name = str(pick("EMAIL_SENDER_NAME", "email_sender_name", "email_sender_name", ""))
        s.email_delivery = str(pick("EMAIL_DELIVERY", "email_delivery", "email_delivery", "smtp"))
        s.smtp_host = str(pick("SMTP_HOST", "smtp_host", "smtp_host", ""))
        s.smtp_port = int(pick("SMTP_PORT", "smtp_port", "smtp_port", 587))
        s.smtp_user = str(pick("SMTP_USER", "smtp_user", "smtp_user", ""))
        s.smtp_password = pick("SMTP_PASSWORD", "smtp_password", "smtp_password", None)
        s.smtp_tls = _truthy(pick("SMTP_TLS", "smtp_tls", "smtp_tls", True), True)
        s.imap_host = str(pick("IMAP_HOST", "imap_host", "imap_host", ""))
        s.imap_port = int(pick("IMAP_PORT", "imap_port", "imap_port", 993))
        s.imap_user = str(pick("IMAP_USER", "imap_user", "imap_user", ""))
        s.imap_password = pick("IMAP_PASSWORD", "imap_password", "imap_password", None)
        s.imap_folder = str(pick("IMAP_FOLDER", "imap_folder", "imap_folder", "INBOX"))

        s.social_headless = _truthy(pick("SOCIAL_HEADLESS", "social_headless", "social_headless", False), False)
        s.browser_headless = _truthy(
            pick("BROWSER_HEADLESS", "browser_headless", "browser_headless", s.social_headless), s.social_headless
        )
        s.browser_executable = pick("BROWSER_EXECUTABLE", "browser_executable", "browser_executable", None)
        s.login_timeout_seconds = int(pick("LOGIN_TIMEOUT_SECONDS", "login_timeout_seconds", "login_timeout_seconds", 300))

        platforms = dict(DEFAULT_PLATFORMS)
        for source in (file_cfg.get("social_platforms"), runtime.get("social_platforms")):
            if isinstance(source, dict):
                for name, cfg in source.items():
                    if isinstance(cfg, dict):
                        platforms.setdefault(name, {}).update(cfg)
        s.social_platforms = platforms

        s.app_username = str(pick("APP_USERNAME", "app_username", "app_username", "admin"))
        s.app_password = pick("APP_PASSWORD", "app_password", "app_password", None)
        s.public_base_url = str(
            pick("PUBLIC_BASE_URL", "public_base_url", "public_base_url", env.get("RENDER_EXTERNAL_URL", ""))
        )
        s.novnc_path = str(pick("NOVNC_PATH", "novnc_path", "novnc_path", "/usr/share/novnc"))
        s.vnc_ws_url = str(pick("VNC_WS_URL", "vnc_ws_url", "vnc_ws_url", "ws://127.0.0.1:6080/websockify"))
        s.cors_origins = str(pick("CORS_ORIGINS", "cors_origins", "cors_origins", ""))

        s.auto_submit_applications = _truthy(
            pick("AUTO_SUBMIT_APPLICATIONS", "auto_submit_applications", "auto_submit_applications", False)
        )
        s.auto_post = _truthy(pick("AUTO_POST", "auto_post", "auto_post", False))
        s.auto_reply_emails = _truthy(pick("AUTO_REPLY_EMAILS", "auto_reply_emails", "auto_reply_emails", False))
        s.require_human_login = _truthy(
            pick("REQUIRE_HUMAN_LOGIN", "require_human_login", "require_human_login", True), True
        )

        s.alert_webhook_url = pick("ALERT_WEBHOOK_URL", "alert_webhook_url", "alert_webhook_url", None)
        s.alert_email_to = str(pick("ALERT_EMAIL_TO", "alert_email_to", "alert_email_to", ""))

        s.max_agent_iterations = int(pick("MAX_AGENT_ITERATIONS", "max_agent_iterations", "max_agent_iterations", 80))
        s.agent_model = pick("AGENT_MODEL", "agent_model", "agent_model", None)

        return s

    def redacted(self) -> dict[str, Any]:
        """Return a JSON-safe view of settings with secrets masked."""
        secret_keys = {"llm_api_key", "tavily_api_key", "smtp_password", "imap_password", "app_password"}
        out: dict[str, Any] = {}
        for key, value in self.__dict__.items():
            if isinstance(value, Path):
                out[key] = str(value)
            elif key in secret_keys:
                out[key] = "***" if value else None
            else:
                out[key] = value
        return out
