from freelancer.apply import apply_to_job, resolve_application_task
from freelancer.models import ApplicationStatus, Job
from freelancer.services import Services
from tests.conftest import route_llm


def _services(settings, fake_llm_factory):
    svc = Services(settings)
    svc.set_llm(fake_llm_factory(route_llm))
    return svc


def test_apply_creates_approval_task(settings, repo, fake_llm_factory):
    job = Job(title="Social Media Manager", company="Acme", description="Contact hr@acme.com to apply.")
    repo.add_job(job)
    svc = _services(settings, fake_llm_factory)

    app = apply_to_job(repo, settings, svc.llm, job, svc.human, svc.email)
    assert app.status == ApplicationStatus.AWAITING_HUMAN
    assert app.human_task_id
    assert app.cv_path
    task = repo.get_human_task(app.human_task_id)
    assert task.kind == "approval"
    assert task.payload["recipient"] == "hr@acme.com"


def test_resolve_approval_sends_email(settings, repo, fake_llm_factory):
    job = Job(title="Social Media Manager", company="Acme", description="Contact hr@acme.com to apply.")
    repo.add_job(job)
    svc = _services(settings, fake_llm_factory)

    app = apply_to_job(repo, settings, svc.llm, job, svc.human, svc.email)
    result = resolve_application_task(repo, settings, svc.email, app.human_task_id, {"approve": True})

    assert result["ok"] is True
    assert result["decision"] == "sent"
    assert repo.get_application(app.id).status == ApplicationStatus.SUBMITTED
    assert repo.get_job(job.id).status == "applied"
    assert list(settings.outbox_dir.glob("*.eml"))


def test_reject_approval(settings, repo, fake_llm_factory):
    job = Job(title="SMM", company="Acme", description="hr@acme.com")
    repo.add_job(job)
    svc = _services(settings, fake_llm_factory)
    app = apply_to_job(repo, settings, svc.llm, job, svc.human, svc.email)
    result = resolve_application_task(repo, settings, svc.email, app.human_task_id, {"reject": True})
    assert result["decision"] == "rejected"
    assert repo.get_application(app.id).status == "withdrawn"


def test_auto_submit_when_enabled(settings, repo, fake_llm_factory):
    settings.auto_submit_applications = True
    job = Job(title="SMM", company="Acme", description="Email hr@acme.com")
    repo.add_job(job)
    svc = _services(settings, fake_llm_factory)
    app = apply_to_job(repo, settings, svc.llm, job, svc.human, svc.email)
    assert app.status == ApplicationStatus.SUBMITTED
    assert list(settings.outbox_dir.glob("*.eml"))


def test_email_body_strips_greeting_signoff_and_meta():
    from freelancer.apply import _email_body

    job = Job(title="SMM", company="Northwind", description="")
    letter = (
        "Hi Northwind team,\n\n"
        "Your brief is the kind I like.\n\n"
        "I have handled brand voice since 2019.\n\n"
        "Thanks for reading.\n\n"
        "Maya Okonkwo\n\n---\n\n174 words, three paragraphs."
    )
    body = _email_body("Maya Okonkwo", letter, job, "maya@example.com")

    assert body.startswith("Hi Northwind,\n\nYour brief is the kind I like.")
    assert body.count("Hi Northwind") == 1
    assert "174 words" not in body
    assert body.rstrip().endswith("maya@example.com")
    assert body.count("Maya Okonkwo") == 1
    assert "Thanks for reading" not in body


def test_email_body_keeps_inline_thanks_paragraph():
    from freelancer.apply import _email_body

    job = Job(title="SMM", company="Acme", description="")
    letter = "Thanks to a small team we shipped fast.\n\nThat is the story I would tell."
    body = _email_body("Maya", letter, job, "maya@example.com")
    assert "Thanks to a small team we shipped fast." in body


def test_email_body_strips_parenthetical_commentary_paragraph():
    from freelancer.apply import _email_body

    job = Job(title="SMM", company="Lumen Health", description="")
    letter = (
        "Hi Lumen Health team,\n\n"
        "The brief is the part I like most.\n\n"
        "I grew the LinkedIn page from 3k to 48k followers.\n\n"
        "Maya Okonkwo\n\n"
        "*(150 words, three paragraphs. Every number comes from the CV.)*"
    )
    body = _email_body("Maya Okonkwo", letter, job, "maya@example.com")

    assert "150 words" not in body
    assert "Every number comes from the CV" not in body
    assert body.count("Maya Okonkwo") == 1
    assert body.rstrip().endswith("maya@example.com")


def test_write_cover_letter_drops_trailing_notes():
    from freelancer.llm import FakeLLMClient
    from freelancer.persona import Persona, write_cover_letter

    persona = Persona(name="Maya Okonkwo")
    llm = FakeLLMClient(
        "Hi team,\n\nA specific paragraph.\n\nMaya Okonkwo\n\n"
        "*(140 words. No invented metrics.)*"
    )
    letter = write_cover_letter(llm, persona, "warm", Job(title="SMM", company="Acme", description=""))

    assert letter.endswith("Maya Okonkwo")
    assert "140 words" not in letter
