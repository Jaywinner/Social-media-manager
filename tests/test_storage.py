from freelancer.models import (
    Application,
    ApplicationStatus,
    ContentItem,
    ContentPlan,
    EmailMessage,
    HumanTask,
    HumanTaskKind,
    Job,
    JobStatus,
)


def test_job_dedupe(repo):
    j1 = Job(title="Social Media Manager", company="Acme", url="https://x/1")
    assert repo.add_job(j1) is True
    j2 = Job(title="Social Media Manager", company="Acme", url="https://x/1")
    assert repo.add_job(j2) is False
    assert len(repo.list_jobs()) == 1
    assert repo.get_job(j1.id).title == "Social Media Manager"


def test_job_status_filter(repo):
    repo.add_job(Job(title="A", company="C"))
    j = Job(title="B", company="C", status=JobStatus.SHORTLISTED)
    repo.add_job(j)
    assert len(repo.list_jobs(status="shortlisted")) == 1
    assert len(repo.list_jobs(status=JobStatus.NEW)) == 1


def test_applications(repo):
    app = Application(job_id="j1", recipient="hr@x.com")
    repo.add_application(app)
    assert repo.get_application(app.id).recipient == "hr@x.com"
    app.status = ApplicationStatus.SUBMITTED
    repo.update_application(app)
    assert repo.list_applications(status="submitted")[0].id == app.id
    assert repo.find_application_for_job("j1").id == app.id


def test_human_tasks(repo):
    task = HumanTask(kind=HumanTaskKind.APPROVAL, title="Approve X")
    repo.add_human_task(task)
    assert len(repo.list_human_tasks(status="open")) == 1
    repo.resolve_human_task(task.id, {"decision": "approved"})
    assert repo.list_human_tasks(status="open") == []
    resolved = repo.get_human_task(task.id)
    assert resolved.resolution["decision"] == "approved"


def test_content_plans(repo):
    plan = ContentPlan(engagement_id="e1", week_start="2026-01-05",
                       items=[ContentItem(platform="instagram", topic="Hi")])
    repo.save_content_plan(plan)
    assert repo.latest_content_plan("e1").items[0].topic == "Hi"
    plan.status = "published"
    repo.update_content_plan(plan)
    assert repo.get_content_plan(plan.id).status == "published"


def test_email_dedupe(repo):
    e1 = EmailMessage(uid="42", subject="Hello", from_addr="a@b.com")
    assert repo.add_email(e1) is not None
    e2 = EmailMessage(uid="42", subject="Hello again", from_addr="a@b.com")
    assert repo.add_email(e2) is None
    assert len(repo.list_emails()) == 1


def test_counts(repo):
    repo.add_job(Job(title="A", company="C"))
    repo.add_application(Application(job_id="j"))
    repo.add_human_task(HumanTask(title="t"))
    counts = repo.counts()
    assert counts["jobs"] == 1
    assert counts["applications"] == 1
    assert counts["human_tasks_open"] == 1
