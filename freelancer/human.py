"""Human-in-the-loop task queue and alerting.

When the agent hits something only a human can do -- a login, a CAPTCHA, an
approval before an irreversible action, or missing information -- it files a
:class:`HumanTask` and alerts the operator.  The operator resolves the task via
the CLI or dashboard; the daemon then continues.
"""

from __future__ import annotations

from typing import Any, Protocol

import httpx

from .config import Settings
from .models import HumanTask, HumanTaskKind, HumanTaskStatus
from .storage import Repository


class AlertChannel(Protocol):
    def send(self, task: HumanTask) -> None: ...


class ConsoleAlerter:
    def send(self, task: HumanTask) -> None:
        bar = "!" * 68
        print(bar)
        print(f"[HUMAN INPUT NEEDED] {task.priority.upper()} · {task.kind}")
        print(f"  {task.title}")
        if task.detail:
            print(f"  {task.detail}")
        print(f"  Task id: {task.id}")
        print(bar)


class WebhookAlerter:
    """POSTs the task as JSON to a webhook (Slack/Discord/Zapier/etc.)."""

    def __init__(self, url: str, timeout: float = 15.0):
        self.url = url
        self.timeout = timeout

    def send(self, task: HumanTask) -> None:
        text = f"Human input needed ({task.kind}): {task.title}"
        if task.detail:
            text += f"\n{task.detail}"
        text += f"\nTask id: {task.id}"
        try:
            httpx.post(self.url, json={"text": text, "task": task.model_dump(mode="json")}, timeout=self.timeout)
        except httpx.HTTPError:
            pass


class EmailAlerter:
    """Sends an alert email via an injected email client."""

    def __init__(self, email_client: Any, to_addr: str, from_name: str = "Freelance Agent"):
        self.email_client = email_client
        self.to_addr = to_addr
        self.from_name = from_name

    def send(self, task: HumanTask) -> None:
        if not self.to_addr:
            return
        body = (
            f"Human input needed ({task.kind}).\n\n{task.title}\n\n{task.detail}\n\n"
            f"Resolve it with:\n  freelancer tasks resolve {task.id} --approve\n"
        )
        try:
            from .email_client import OutgoingEmail

            self.email_client.send(
                OutgoingEmail(to=self.to_addr, subject=f"[Freelance Agent] {task.title}", body=body)
            )
        except Exception:
            pass


class AlertManager:
    def __init__(self, channels: list[AlertChannel] | None = None):
        self.channels = channels or []

    def notify(self, task: HumanTask) -> None:
        for channel in self.channels:
            try:
                channel.send(task)
            except Exception:
                continue


def build_alert_manager(settings: Settings, email_client: Any = None) -> AlertManager:
    channels: list[AlertChannel] = [ConsoleAlerter()]
    if settings.alert_webhook_url:
        channels.append(WebhookAlerter(settings.alert_webhook_url))
    if settings.alert_email_to and email_client is not None:
        channels.append(EmailAlerter(email_client, settings.alert_email_to, settings.email_sender_name))
    return AlertManager(channels)


class HumanTaskService:
    """Creates tasks, notifies humans, and resolves tasks."""

    def __init__(self, repo: Repository, alerts: AlertManager | None = None):
        self.repo = repo
        self.alerts = alerts or AlertManager([ConsoleAlerter()])

    def create(
        self,
        *,
        kind: HumanTaskKind,
        title: str,
        detail: str = "",
        payload: dict[str, Any] | None = None,
        priority: str = "normal",
        related_type: str = "",
        related_id: str = "",
        notify: bool = True,
    ) -> HumanTask:
        task = HumanTask(
            kind=kind,
            title=title,
            detail=detail,
            payload=payload or {},
            priority=priority,
            related_type=related_type,
            related_id=related_id,
        )
        self.repo.add_human_task(task)
        if notify:
            self.alerts.notify(task)
        return task

    def list_open(self, kind: str | None = None) -> list[HumanTask]:
        return self.repo.list_human_tasks(status=HumanTaskStatus.OPEN, kind=kind)

    def find_open(
        self,
        *,
        kind: str | None = None,
        related_type: str | None = None,
        related_id: str | None = None,
        payload_match: dict[str, Any] | None = None,
    ) -> HumanTask | None:
        """Return an existing open task matching the given criteria, if any."""
        for task in self.list_open(kind=kind):
            if related_type is not None and task.related_type != related_type:
                continue
            if related_id is not None and task.related_id != related_id:
                continue
            if payload_match and any(task.payload.get(k) != v for k, v in payload_match.items()):
                continue
            return task
        return None

    def get(self, task_id: str) -> HumanTask | None:
        return self.repo.get_human_task(task_id)

    def resolve(self, task_id: str, resolution: dict[str, Any] | None = None) -> HumanTask | None:
        return self.repo.resolve_human_task(task_id, resolution)

    def is_resolved(self, task_id: str) -> bool:
        task = self.repo.get_human_task(task_id)
        return bool(task and task.status == HumanTaskStatus.RESOLVED)
