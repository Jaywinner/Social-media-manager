"""Application workflow: tailor a CV, write a cover letter, submit or escalate.

The default posture is *human-in-the-loop*: the agent prepares a complete
application package and files an approval task.  Only when
``AUTO_SUBMIT_APPLICATIONS`` is enabled does it send without asking first.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .config import Settings
from .cv import save_cv_bundle
from .email_client import EmailClient, OutgoingEmail
from .human import HumanTaskService
from .llm import LLMClient
from .models import (
    Application,
    ApplicationStatus,
    HumanTaskKind,
    Job,
    JobStatus,
    slugify,
    utcnow,
)
from .persona import load_base_cv, load_persona, load_voice, tailor_cv, write_cover_letter
from .storage import Repository

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def extract_recipient(text: str) -> str:
    match = _EMAIL_RE.search(text or "")
    return match.group(0) if match else ""


_GREETING_RE = re.compile(r"^(hi|hello|hey|dear)\b[^\n]*\n+", re.I)
_SIGNOFF_RE = re.compile(r"^(best|kind|warm|regards|sincerely|thanks|cheers)\b", re.I)
_RULE_RE = re.compile(r"\n+-{3,}[ \t]*\n.*$", re.S)
# A whole paragraph the model wrapped in parentheses/italics, e.g.
# "*(150 words, three paragraphs. Every number comes from the CV.)*"
_COMMENTARY_PARA_RE = re.compile(r"^[*_]{0,2}\(.*\)[*_]{0,2}$", re.S)


def _is_signoff(line: str) -> bool:
    stripped = line.strip()
    return bool(_SIGNOFF_RE.match(stripped)) and len(stripped.split()) <= 4


def _is_closing(line: str, persona_name: str) -> bool:
    stripped = line.strip()
    return _is_signoff(stripped) or (persona_name and stripped.casefold() == persona_name.casefold())


def _cover_paragraphs(cover_letter: str, persona_name: str = "") -> str:
    """Strip the greeting, sign-off and any trailing commentary from a letter.

    The letter is generated as a standalone document (greeting + signature) and
    the model sometimes appends a note after a ``---`` rule; the email body adds
    its own header and footer, so only the paragraphs belong in the body.
    """
    text = _RULE_RE.sub("", cover_letter or "").strip()
    text = _GREETING_RE.sub("", text)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    while paragraphs and _COMMENTARY_PARA_RE.match(paragraphs[-1]):
        paragraphs.pop()
    while paragraphs:
        lines = [ln.strip() for ln in paragraphs[-1].splitlines() if ln.strip()]
        if len(lines) > 4 or not lines or not _is_closing(lines[0], persona_name):
            break
        remaining = [ln for ln in lines if not _is_closing(ln, persona_name)]
        if remaining:
            paragraphs[-1] = "\n".join(remaining)
            break
        paragraphs.pop()
    return "\n\n".join(paragraphs).strip()


def _email_body(persona_name: str, cover_letter: str, job: Job, persona_links: str) -> str:
    return (
        f"Hi {job.company or 'there'},\n\n"
        f"{_cover_paragraphs(cover_letter, persona_name)}\n\n"
        f"Best regards,\n{persona_name}\n{persona_links}\n"
    ).strip()


def prepare_application(settings: Settings, llm: LLMClient, job: Job) -> Application:
    """Build a tailored CV + cover letter and return a DRAFT application."""
    settings.ensure_dirs()
    persona = load_persona(settings.profile_path)
    base_cv = load_base_cv(settings.persona_dir)
    voice = load_voice(settings.persona_dir)

    tailored = tailor_cv(llm, persona, base_cv, job)
    bundle = save_cv_bundle(settings, job, tailored)
    cover = write_cover_letter(llm, persona, voice, job)

    cover_path = settings.generated_dir / f"{slugify(job.company)}-{slugify(job.title)}-cover-{job.id[-6:]}.txt"
    cover_path.write_text(cover)

    links = " · ".join(x for x in [persona.portfolio, persona.linkedin, persona.email] if x)
    recipient = extract_recipient(job.description) or extract_recipient(job.requirements and " ".join(job.requirements) or "")
    subject = f"Application: {job.title} — {persona.name}"
    body = _email_body(persona.name, cover, job, links)

    package: dict[str, Any] = {
        "subject": subject,
        "body": body,
        "recipient": recipient,
        "attachments": [str(bundle.pdf_path)],
        "cover_letter_path": str(cover_path),
        "job_url": job.url,
    }
    return Application(
        job_id=job.id,
        channel="email" if recipient else "portal",
        recipient=recipient,
        cv_path=str(bundle.pdf_path),
        cover_letter=cover,
        status=ApplicationStatus.DRAFT,
        package=package,
    )


def send_application(
    repo: Repository,
    settings: Settings,
    email_client: EmailClient,
    app: Application,
    job: Job,
    *,
    recipient: str | None = None,
) -> Application:
    """Send a prepared application by email and record the result."""
    to_addr = recipient or app.recipient or app.package.get("recipient", "")
    if not to_addr:
        raise ValueError("No recipient email address is available for this application.")

    email_client.send(
        OutgoingEmail(
            to=to_addr,
            subject=app.package.get("subject") or f"Application: {job.title}",
            body=app.package.get("body") or app.cover_letter,
            attachments=app.package.get("attachments", []),
        )
    )
    app.recipient = to_addr
    app.status = ApplicationStatus.SUBMITTED
    app.submitted_at = utcnow()
    repo.update_application(app)

    job.status = JobStatus.APPLIED
    repo.update_job(job)
    return app


def apply_to_job(
    repo: Repository,
    settings: Settings,
    llm: LLMClient,
    job: Job,
    human: HumanTaskService,
    email_client: EmailClient,
) -> Application:
    """Prepare and either submit or escalate an application for ``job``."""
    existing = repo.find_application_for_job(job.id)
    if existing and existing.status not in {ApplicationStatus.REJECTED, ApplicationStatus.WITHDRAWN}:
        return existing

    app = prepare_application(settings, llm, job)
    repo.add_application(app)

    if settings.auto_submit_applications and app.recipient:
        send_application(repo, settings, email_client, app, job)
        return app

    reason = (
        f"Ready to apply to {job.title} at {job.company}. "
        + ("A recipient email was found; approve to send." if app.recipient else "No recipient email found; please provide one or apply on the portal.")
    )
    task = human.create(
        kind=HumanTaskKind.APPROVAL if app.recipient else HumanTaskKind.MANUAL_APPLY,
        title=f"Approve application: {job.title} @ {job.company}",
        detail=reason,
        payload={
            "application_id": app.id,
            "job_id": job.id,
            "job_url": job.url,
            "recipient": app.recipient,
            "subject": app.package.get("subject"),
            "attachments": app.package.get("attachments", []),
            "cover_letter": app.cover_letter,
            "actions": "resolve with --approve [--recipient EMAIL] or --reject",
        },
        related_type="application",
        related_id=app.id,
    )
    app.status = ApplicationStatus.AWAITING_HUMAN
    app.human_task_id = task.id
    repo.update_application(app)
    return app


def resolve_application_task(
    repo: Repository,
    settings: Settings,
    email_client: EmailClient,
    task_id: str,
    resolution: dict[str, Any],
) -> dict[str, Any]:
    """Handle a human's decision on an application approval/manual-apply task."""
    task = repo.get_human_task(task_id)
    if task is None:
        return {"ok": False, "error": "task not found"}

    app_id = task.payload.get("application_id") or task.related_id
    app = repo.get_application(app_id) if app_id else None
    if app is None:
        return {"ok": False, "error": "application not found"}
    job = repo.get_job(app.job_id)
    if job is None:
        return {"ok": False, "error": "job not found"}

    if resolution.get("reject") or resolution.get("rejected"):
        app.status = ApplicationStatus.WITHDRAWN
        repo.update_application(app)
        repo.resolve_human_task(task_id, {"decision": "rejected"})
        return {"ok": True, "decision": "rejected", "application_id": app.id}

    recipient = resolution.get("recipient") or task.payload.get("recipient") or app.recipient
    if not recipient:
        return {"ok": False, "error": "no recipient email; supply --recipient"}

    send_application(repo, settings, email_client, app, job, recipient=recipient)
    repo.resolve_human_task(task_id, {"decision": "approved", "recipient": recipient})
    return {"ok": True, "decision": "sent", "application_id": app.id, "recipient": recipient}


def cover_letter_path(app: Application) -> Path | None:
    path = app.package.get("cover_letter_path")
    return Path(path) if path else None
