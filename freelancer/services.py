"""Shared service container used by the CLI, daemon and dashboard."""

from __future__ import annotations

from .config import Settings
from .email_client import EmailClient, build_email_client
from .human import AlertManager, HumanTaskService, build_alert_manager
from .llm import LLMClient, get_llm
from .storage import Repository
from .websearch import WebSearch, build_web_search


class Services:
    def __init__(self, settings: Settings):
        self.settings = settings
        settings.ensure_dirs()
        self.repo = Repository(settings.db_path)
        self.email: EmailClient = build_email_client(settings)
        self.alerts: AlertManager = build_alert_manager(settings, self.email)
        self.human = HumanTaskService(self.repo, self.alerts)
        self._llm: LLMClient | None = None
        self._web: WebSearch | None = None

    @property
    def llm(self) -> LLMClient:
        if self._llm is None:
            self._llm = get_llm(self.settings)
        return self._llm

    @property
    def web_search(self) -> WebSearch:
        if self._web is None:
            self._web = build_web_search(self.settings)
        return self._web

    def set_llm(self, client: LLMClient) -> None:
        """Inject an LLM client (used by tests)."""
        self._llm = client

    def set_web_search(self, web: WebSearch) -> None:
        self._web = web
