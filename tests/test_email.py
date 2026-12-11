from email.message import EmailMessage as PyEmail
from pathlib import Path

from freelancer.email_client import FileEmailClient, OutgoingEmail
from freelancer.email_triage import process_inbox
from freelancer.models import Application, ApplicationStatus, Job
from freelancer.services import Services
from tests.conftest import route_llm


def _write_eml(path: Path, sender: str, subject: str, body: str) -> None:
    msg = PyEmail()
    msg["From"] = sender
    msg["To"] = "maya@example.com"
    msg["Subject"] = subject
    msg["Date"] = "Mon, 01 Jan 2026 10:00:00 +0000"
    msg.set_content(body)
    path.write_bytes(bytes(msg))


def test_send_writes_eml_with_attachment(settings):
    client = FileEmailClient(settings)
    attachment = settings.generated_dir / "cv.pdf"
    attachment.write_bytes(b"%PDF-1.4 fake")
    path = client.send(
        OutgoingEmail(to="hr@acme.com", subject="Application", body="Hello", attachments=[str(attachment)])
    )
    assert Path(path).exists()
    assert Path(path).suffix == ".eml"
    raw = Path(path).read_bytes()
    assert b"cv.pdf" in raw


def test_fetch_reads_inbox(settings):
    _write_eml(settings.inbox_dir / "m1.eml", "Recruiter <hr@acme.com>", "Interview", "Can we chat?")
    client = FileEmailClient(settings)
    messages = client.fetch()
    assert len(messages) == 1
    assert "hr@acme.com" in messages[0].from_addr
    assert "chat" in messages[0].body


def test_process_inbox_updates_application(settings, repo, fake_llm_factory):
    job = Job(title="Social Media Manager", company="Acme")
    repo.add_job(job)
    app = Application(job_id=job.id, recipient="hr@acme.com", status=ApplicationStatus.SUBMITTED)
    repo.add_application(app)
    _write_eml(settings.inbox_dir / "m1.eml", "hr@acme.com", "Interview invite", "Let's talk this week.")

    svc = Services(settings)
    svc.set_llm(fake_llm_factory(route_llm))
    summary = process_inbox(repo, settings, svc.llm, svc.email, svc.human)

    assert summary["new"] == 1
    assert repo.get_application(app.id).status == ApplicationStatus.INTERVIEW
    open_tasks = repo.list_human_tasks(status="open")
    assert any(t.related_type == "email" for t in open_tasks)
