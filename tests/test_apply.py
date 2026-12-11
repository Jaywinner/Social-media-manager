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
