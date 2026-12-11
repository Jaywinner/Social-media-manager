"""Inbox triage: classify incoming mail, draft replies, update applications.

Replies are drafted in the candidate's voice.  By default they are filed for
human approval; enable ``AUTO_REPLY_EMAILS`` to send safe replies directly.
"""

from __future__ import annotations

from typing import Any

from .config import Settings
from .email_client import EmailClient, OutgoingEmail
from .human import HumanTaskService
from .llm import LLMClient
from .models import (
    ApplicationStatus,
    EmailClassification,
    EmailMessage,
    HumanTaskKind,
    JobStatus,
)
from .persona import load_persona, load_voice
from .storage import Repository

TRIAGE_SYSTEM = """You triage a freelancer's inbox. The freelancer is a social
media manager applying to and serving clients. Return ONLY JSON:
{
  "classification": one of ["recruiter_reply","interview_invite","offer",
    "rejection","job_alert","client_request","spam","other"],
  "needs_reply": true/false,
  "draft_reply": "the reply text if needs_reply, else empty string",
  "summary": "one short line summarising the message"
}
Rules: reply in the freelancer's voice, concise and warm. For interview invites,
confirm interest and ask for time/format details. Never invent availability,
rates, or commitments beyond the context. Sign with the freelancer's name.
"""

_REPLY_KINDS = {
    EmailClassification.RECRUITER_REPLY,
    EmailClassification.INTERVIEW_INVITE,
    EmailClassification.CLIENT_REQUEST,
}


def _status_updates(classification: EmailClassification) -> tuple[ApplicationStatus | None, JobStatus | None]:
    if classification == EmailClassification.INTERVIEW_INVITE:
        return ApplicationStatus.INTERVIEW, JobStatus.INTERVIEWING
    if classification == EmailClassification.OFFER:
        return ApplicationStatus.OFFER, JobStatus.OFFER
    if classification == EmailClassification.REJECTION:
        return ApplicationStatus.REJECTED, JobStatus.REJECTED
    if classification == EmailClassification.RECRUITER_REPLY:
        return ApplicationStatus.ACKNOWLEDGED, None
    return None, None


def triage_email(llm: LLMClient, settings: Settings, email: EmailMessage) -> dict[str, Any]:
    persona = load_persona(settings.profile_path)
    voice = load_voice(settings.persona_dir)
    user = (
        f"## Freelancer\nName: {persona.name}\nHeadline: {persona.headline}\n"
        f"Availability: {persona.availability}\nRate: {persona.hourly_rate}\n\n"
        f"## Voice guide\n{voice}\n\n"
        f"## Email\nFrom: {email.from_addr}\nSubject: {email.subject}\n\n{email.body}\n"
    )
    try:
        data = llm.complete_json(TRIAGE_SYSTEM, user, temperature=0.3, max_tokens=900)
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    return data


def _match_application(repo: Repository, email: EmailMessage):
    apps = repo.list_applications()
    from_lower = (email.from_addr or "").lower()
    haystack = f"{email.subject} {email.body}".lower()
    for app in apps:
        if app.recipient and app.recipient.lower() in from_lower:
            return app
    for app in apps:
        job = repo.get_job(app.job_id)
        if job and job.company and job.company.lower() in haystack:
            return app
    return None


def process_inbox(
    repo: Repository,
    settings: Settings,
    llm: LLMClient,
    email_client: EmailClient,
    human: HumanTaskService,
    *,
    limit: int = 25,
) -> dict[str, Any]:
    fetched = email_client.fetch(settings.imap_folder, limit=limit)
    new_emails: list[EmailMessage] = []
    for email in fetched:
        if repo.add_email(email) is not None:
            new_emails.append(email)

    handled = 0
    replies_drafted = 0
    replies_sent = 0
    for email in new_emails:
        data = triage_email(llm, settings, email)
        try:
            email.classification = EmailClassification(data.get("classification", "other"))
        except ValueError:
            email.classification = EmailClassification.OTHER
        needs_reply = bool(data.get("needs_reply"))
        draft = str(data.get("draft_reply", "") or "").strip()
        email.draft_reply = draft

        app = _match_application(repo, email)
        if app:
            email.related_application = app.id
            app_status, job_status = _status_updates(email.classification)
            if app_status:
                app.status = app_status
                repo.update_application(app)
            if job_status:
                job = repo.get_job(app.job_id)
                if job:
                    job.status = job_status
                    repo.update_job(job)

        if needs_reply and draft:
            replies_drafted += 1
            if settings.auto_reply_emails and email.classification in {c.value for c in _REPLY_KINDS}:
                send_reply(email_client, settings, email, draft)
                email.sent_reply = True
                replies_sent += 1
            else:
                human.create(
                    kind=HumanTaskKind.APPROVAL,
                    title=f"Review reply: {email.subject or email.from_addr}",
                    detail=f"Draft reply prepared for {email.from_addr}.",
                    payload={
                        "email_id": email.id,
                        "to": email.from_addr,
                        "subject": f"Re: {email.subject}",
                        "draft": draft,
                        "actions": "resolve with --approve to send, or --reject",
                    },
                    related_type="email",
                    related_id=email.id,
                )
        email.handled = True
        repo.update_email(email)
        handled += 1

    return {
        "fetched": len(fetched),
        "new": len(new_emails),
        "handled": handled,
        "replies_drafted": replies_drafted,
        "replies_sent": replies_sent,
    }


def send_reply(email_client: EmailClient, settings: Settings, email: EmailMessage, body: str) -> str:
    return email_client.send(
        OutgoingEmail(
            to=email.from_addr,
            subject=f"Re: {email.subject}" if not email.subject.lower().startswith("re:") else email.subject,
            body=body,
        )
    )


def resolve_email_task(
    repo: Repository,
    settings: Settings,
    email_client: EmailClient,
    task_id: str,
    resolution: dict[str, Any],
) -> dict[str, Any]:
    task = repo.get_human_task(task_id)
    if task is None:
        return {"ok": False, "error": "task not found"}
    email_id = task.payload.get("email_id") or task.related_id
    email = repo.get_email(email_id) if email_id else None
    if email is None:
        return {"ok": False, "error": "email not found"}

    if resolution.get("reject") or resolution.get("rejected"):
        repo.resolve_human_task(task_id, {"decision": "rejected"})
        return {"ok": True, "decision": "rejected"}

    body = resolution.get("body") or task.payload.get("draft") or email.draft_reply
    to = resolution.get("to") or task.payload.get("to") or email.from_addr
    email_client.send(
        OutgoingEmail(
            to=to,
            subject=task.payload.get("subject") or f"Re: {email.subject}",
            body=body,
        )
    )
    email.sent_reply = True
    repo.update_email(email)
    repo.resolve_human_task(task_id, {"decision": "sent", "to": to})
    return {"ok": True, "decision": "sent", "to": to}
