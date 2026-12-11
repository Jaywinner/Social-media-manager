from freelancer.human import AlertManager, HumanTaskService
from freelancer.models import ContentItem, ContentPlan, Engagement
from freelancer.social import (
    DryRunPoster,
    connect_account,
    plan_week,
    publish_plan,
    save_storage_state,
)
from tests.conftest import route_llm


def _engagement():
    return Engagement(
        company="Acme",
        platforms=["instagram", "linkedin"],
        brand_brief="A coffee brand",
        audience="urban coffee lovers",
        tone="warm and playful",
        goals=["grow followers", "drive store visits"],
    )


def test_plan_week(settings, fake_llm_factory):
    eng = _engagement()
    plan = plan_week(fake_llm_factory(route_llm), eng, week_start="2026-01-05", days=2)
    assert len(plan.items) == 2
    assert plan.items[0].platform == "instagram"
    assert plan.items[1].hashtags


def test_publish_with_connected_account(settings, repo):
    eng = _engagement()
    repo.add_engagement(eng)
    state = settings.storage_states_dir / "instagram.json"
    state.write_text("{}")
    connect_account(repo, eng, "instagram", storage_state_path=str(state))

    plan = ContentPlan(
        engagement_id=eng.id,
        items=[ContentItem(platform="instagram", caption="Hello world", hashtags=["coffee"])],
    )
    repo.save_content_plan(plan)
    human = HumanTaskService(repo, AlertManager([]))

    logs = publish_plan(repo, eng, plan, DryRunPoster(), human)
    assert len(logs) == 1
    assert logs[0].status == "dry_run"
    assert repo.get_content_plan(plan.id).items[0].status == "posted"


def test_publish_without_account_creates_login_task(settings, repo):
    eng = _engagement()
    repo.add_engagement(eng)
    plan = ContentPlan(engagement_id=eng.id, items=[ContentItem(platform="instagram", caption="Hi")])
    repo.save_content_plan(plan)
    human = HumanTaskService(repo, AlertManager([]))

    logs = publish_plan(repo, eng, plan, DryRunPoster(), human)
    assert logs == []
    tasks = repo.list_human_tasks(status="open")
    assert any(t.kind == "login_handoff" for t in tasks)
    assert repo.get_content_plan(plan.id).items[0].status == "skipped"


def test_publish_dedupes_login_tasks_and_skips_posted(settings, repo):
    eng = _engagement()
    repo.add_engagement(eng)
    plan = ContentPlan(engagement_id=eng.id, items=[ContentItem(platform="instagram", caption="Hi")])
    repo.save_content_plan(plan)
    human = HumanTaskService(repo, AlertManager([]))

    publish_plan(repo, eng, plan, DryRunPoster(), human)  # no account -> one login task
    publish_plan(repo, eng, plan, DryRunPoster(), human)  # repeat -> must not duplicate
    login_tasks = [t for t in repo.list_human_tasks(status="open") if t.kind == "login_handoff"]
    assert len(login_tasks) == 1

    state = settings.storage_states_dir / "instagram.json"
    state.write_text("{}")
    connect_account(repo, eng, "instagram", storage_state_path=str(state))
    first = publish_plan(repo, eng, plan, DryRunPoster(), human)
    assert len(first) == 1
    second = publish_plan(repo, eng, plan, DryRunPoster(), human)
    assert second == []  # already posted items are skipped


def test_save_storage_state_validation(settings, tmp_path):
    good = tmp_path / "state.json"
    good.write_text('{"cookies": [], "origins": []}')
    dest = save_storage_state(settings, "instagram", good)
    assert dest.exists()

    bad = tmp_path / "bad.json"
    bad.write_text('{"not": "a state"}')
    try:
        save_storage_state(settings, "instagram", bad)
        assert False, "expected ValueError"
    except ValueError:
        pass
