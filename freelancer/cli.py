"""Command-line interface for the freelance agent.

The agent (and humans) drive everything through these commands, e.g.::

    python -m freelancer jobs search --limit 10
    python -m freelancer jobs shortlist <job_id>
    python -m freelancer apply <job_id>
    python -m freelancer inbox check
    python -m freelancer tasks list
    python -m freelancer tasks resolve <task_id> --approve
    python -m freelancer social plan <engagement_id> --days 7
    python -m freelancer agent run --workflow daily
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .apply import apply_to_job, resolve_application_task
from .config import Settings
from .email_triage import process_inbox, resolve_email_task
from .models import (
    ApplicationStatus,
    Engagement,
    HumanTaskKind,
    JobStatus,
)
from .persona import load_persona, render_master_cv
from .search import DemoJobProvider, FileJobProvider, RemoteJobProvider, TavilyJobProvider, search_and_ingest
from .services import Services
from .social import (
    build_poster,
    capture_login_interactive,
    connect_account,
    plan_preview,
    plan_week,
    publish_plan,
    request_publish_approval,
    save_storage_state,
)
from .trends import research_trends


# ---------------------------------------------------------------------------
# output helpers
# ---------------------------------------------------------------------------
def _emit(data: Any) -> None:
    print(json.dumps(data, indent=2, default=str))


def _val(value):
    return getattr(value, "value", value)


def _job_line(job) -> str:
    loc = job.location or ("remote" if job.remote else "")
    salary = f" · {job.salary}" if job.salary else ""
    return f"[{job.id}] {job.title} @ {job.company or '?'} ({loc}){salary}  <{_val(job.status)}>"


def _task_line(task) -> str:
    return f"[{task.id}] ({_val(task.kind)}/{task.priority}) {task.title}  <{_val(task.status)}>"


def _app_line(app) -> str:
    return f"[{app.id}] job={app.job_id} -> {app.recipient or '(no recipient)'}  <{_val(app.status)}>"


def _eng_line(eng) -> str:
    accts = ", ".join(f"{a.platform}{'✓' if a.connected else '·'}" for a in eng.accounts) or "no accounts"
    return f"[{eng.id}] {eng.company} — {eng.role_title}  <{_val(eng.status)}>  [{accts}]"


def _split_csv(value: str | None) -> list[str]:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------
def cmd_init(args, svc: Services) -> int:
    svc.settings.ensure_dirs()
    print("Freelance agent initialised.")
    print(f"  root:   {svc.settings.root}")
    print(f"  data:   {svc.settings.data_dir}")
    print(f"  db:     {svc.settings.db_path}")
    print(f"  persona:{svc.settings.persona_dir}")
    print("\nNext steps:")
    print("  python -m freelancer persona show")
    print("  python -m freelancer jobs search")
    print("  python -m freelancer agent run --workflow daily")
    return 0


def cmd_status(args, svc: Services) -> int:
    counts = svc.repo.counts()
    open_tasks = svc.human.list_open()
    if args.json:
        _emit({"counts": counts, "open_tasks": [t.model_dump(mode="json") for t in open_tasks]})
        return 0
    print("Status")
    for k, v in counts.items():
        print(f"  {k:26} {v}")
    print(f"\nOpen human tasks: {len(open_tasks)}")
    for t in open_tasks:
        print(f"  {_task_line(t)}")
    return 0


def cmd_config(args, svc: Services) -> int:
    _emit(svc.settings.redacted())
    return 0


def cmd_persona_show(args, svc: Services) -> int:
    persona = load_persona(svc.settings.profile_path)
    _emit(persona.model_dump())
    return 0


def cmd_persona_cv(args, svc: Services) -> int:
    persona = load_persona(svc.settings.profile_path)
    print(render_master_cv(persona))
    return 0


def _make_provider(settings: Settings, name: str, svc: Services):
    if name == "demo":
        return DemoJobProvider()
    if name == "file":
        path = settings.data_dir / "jobs_source.json"
        return FileJobProvider(path) if path.exists() else DemoJobProvider()
    if name == "tavily" and settings.tavily_api_key:
        return TavilyJobProvider(settings.tavily_api_key, svc.llm)
    if name == "remote":
        return RemoteJobProvider()
    return DemoJobProvider()


def cmd_jobs_search(args, svc: Services) -> int:
    name = args.provider or svc.settings.search_provider
    provider = _make_provider(svc.settings, name, svc)
    queries = args.query or svc.settings.job_search_queries
    added, total = search_and_ingest(provider, svc.repo, queries, location=args.location or "", limit=args.limit)
    if args.json:
        _emit({"provider": getattr(provider, "name", name), "found": total,
               "added": len(added), "jobs": [j.model_dump(mode="json") for j in added]})
        return 0
    print(f"Searched with '{getattr(provider, 'name', name)}': found {total}, added {len(added)} new.")
    for job in added:
        print("  " + _job_line(job))
    return 0


def cmd_jobs_list(args, svc: Services) -> int:
    jobs = svc.repo.list_jobs(status=args.status, limit=args.limit)
    if args.json:
        _emit([j.model_dump(mode="json") for j in jobs])
        return 0
    if not jobs:
        print("No jobs.")
        return 0
    for job in jobs:
        print(_job_line(job))
    return 0


def cmd_jobs_show(args, svc: Services) -> int:
    job = svc.repo.get_job(args.job_id)
    if not job:
        print(f"Job not found: {args.job_id}", file=sys.stderr)
        return 1
    _emit(job.model_dump(mode="json"))
    return 0


def cmd_jobs_shortlist(args, svc: Services) -> int:
    job = svc.repo.get_job(args.job_id)
    if not job:
        print(f"Job not found: {args.job_id}", file=sys.stderr)
        return 1
    job.status = JobStatus.SHORTLISTED
    svc.repo.update_job(job)
    print(f"Shortlisted: {_job_line(job)}")
    return 0


def cmd_apply(args, svc: Services) -> int:
    job = svc.repo.get_job(args.job_id)
    if not job:
        print(f"Job not found: {args.job_id}", file=sys.stderr)
        return 1
    app = apply_to_job(svc.repo, svc.settings, svc.llm, job, svc.human, svc.email)
    if args.json:
        _emit(app.model_dump(mode="json"))
        return 0
    print(f"Application {_val(app.status)}: {_app_line(app)}")
    if app.cv_path:
        print(f"  CV: {app.cv_path}")
    if app.human_task_id:
        print(f"  Human task: {app.human_task_id}  (see: python -m freelancer tasks list)")
    return 0


def cmd_applications_list(args, svc: Services) -> int:
    apps = svc.repo.list_applications(status=args.status)
    if args.json:
        _emit([a.model_dump(mode="json") for a in apps])
        return 0
    if not apps:
        print("No applications.")
        return 0
    for app in apps:
        print(_app_line(app))
    return 0


def cmd_applications_show(args, svc: Services) -> int:
    app = svc.repo.get_application(args.app_id)
    if not app:
        print(f"Application not found: {args.app_id}", file=sys.stderr)
        return 1
    _emit(app.model_dump(mode="json"))
    return 0


def cmd_inbox_check(args, svc: Services) -> int:
    summary = process_inbox(svc.repo, svc.settings, svc.llm, svc.email, svc.human, limit=args.limit)
    if args.json:
        _emit(summary)
        return 0
    print("Inbox checked:")
    for k, v in summary.items():
        print(f"  {k:16} {v}")
    return 0


def cmd_inbox_list(args, svc: Services) -> int:
    handled = None if args.all else False
    emails = svc.repo.list_emails(handled=handled, limit=args.limit)
    if args.json:
        _emit([e.model_dump(mode="json") for e in emails])
        return 0
    if not emails:
        print("No emails.")
        return 0
    for e in emails:
        flag = "handled" if e.handled else "new"
        reply = " [reply sent]" if e.sent_reply else (" [draft]" if e.draft_reply else "")
        print(f"[{e.id}] <{e.classification}/{flag}> {e.from_addr}: {e.subject}{reply}")
    return 0


def cmd_tasks_list(args, svc: Services) -> int:
    status = None if args.all else "open"
    tasks = svc.repo.list_human_tasks(status=status, kind=args.kind)
    if args.json:
        _emit([t.model_dump(mode="json") for t in tasks])
        return 0
    if not tasks:
        print("No human tasks.")
        return 0
    for task in tasks:
        print(_task_line(task))
    return 0


def cmd_tasks_show(args, svc: Services) -> int:
    task = svc.repo.get_human_task(args.task_id)
    if not task:
        print(f"Task not found: {args.task_id}", file=sys.stderr)
        return 1
    _emit(task.model_dump(mode="json"))
    return 0


def cmd_tasks_add(args, svc: Services) -> int:
    payload = json.loads(args.payload) if args.payload else {}
    try:
        kind = HumanTaskKind(args.kind)
    except ValueError:
        kind = HumanTaskKind.OTHER
    task = svc.human.create(
        kind=kind,
        title=args.title,
        detail=args.detail or "",
        payload=payload,
        priority=args.priority,
    )
    print(f"Created human task [{task.id}] ({task.kind}) {task.title}")
    return 0


def cmd_tasks_resolve(args, svc: Services) -> int:
    task = svc.repo.get_human_task(args.task_id)
    if not task:
        print(f"Task not found: {args.task_id}", file=sys.stderr)
        return 1

    resolution: dict[str, Any] = {}
    if args.approve:
        resolution["approve"] = True
    if args.reject:
        resolution["reject"] = True
    if args.recipient:
        resolution["recipient"] = args.recipient
    if args.body:
        resolution["body"] = args.body
    if args.note:
        resolution["note"] = args.note

    # Application approval / manual apply.
    if task.payload.get("application_id") or (
        task.related_type == "application"
    ):
        result = resolve_application_task(
            svc.repo, svc.settings, svc.email, task.id, resolution
        )
        _emit(result)
        return 0 if result.get("ok") else 1

    # Email reply approval.
    if task.related_type == "email" or task.payload.get("email_id"):
        result = resolve_email_task(svc.repo, svc.settings, svc.email, task.id, resolution)
        _emit(result)
        return 0 if result.get("ok") else 1

    # Login handoff: connect an account from a provided storage_state.
    if task.kind == HumanTaskKind.LOGIN_HANDOFF.value:
        eng_id = task.payload.get("engagement_id")
        platform = task.payload.get("platform")
        eng = svc.repo.get_engagement(eng_id) if eng_id else None
        if eng and platform and args.state:
            dest = save_storage_state(svc.settings, platform, args.state)
            acct = connect_account(svc.repo, eng, platform, storage_state_path=str(dest), handle=args.handle or "")
            svc.repo.resolve_human_task(task.id, {"connected": True, "storage_state": str(dest)})
            _emit({"ok": True, "connected": acct.platform, "storage_state": str(dest)})
            return 0
        svc.repo.resolve_human_task(task.id, resolution or {"note": args.note or "resolved"})
        _emit({"ok": True, "note": "task resolved; pass --state PATH to connect an account"})
        return 0

    # Content-plan approval: publish on approve.
    if task.related_type == "content_plan" and (args.approve or args.reject):
        plan_id = task.payload.get("plan_id")
        plan = svc.repo.get_content_plan(plan_id) if plan_id else None
        if plan is None:
            print("Content plan not found", file=sys.stderr)
            return 1
        if args.reject:
            svc.repo.resolve_human_task(task.id, {"decision": "rejected"})
            _emit({"ok": True, "decision": "rejected"})
            return 0
        eng = svc.repo.get_engagement(plan.engagement_id)
        logs = publish_plan(svc.repo, eng, plan, build_poster(svc.settings), svc.human)
        svc.repo.resolve_human_task(task.id, {"decision": "approved"})
        _emit({"ok": True, "decision": "published", "posts": [l.model_dump(mode="json") for l in logs]})
        return 0

    # Generic resolution.
    svc.repo.resolve_human_task(task.id, resolution or {"note": args.note or "resolved"})
    _emit({"ok": True, "task_id": task.id, "resolution": resolution})
    return 0


def cmd_engagements_list(args, svc: Services) -> int:
    engs = svc.repo.list_engagements()
    if args.json:
        _emit([e.model_dump(mode="json") for e in engs])
        return 0
    if not engs:
        print("No engagements.")
        return 0
    for eng in engs:
        print(_eng_line(eng))
    return 0


def cmd_engagements_add(args, svc: Services) -> int:
    eng = Engagement(
        company=args.company,
        role_title=args.role or "Social Media Manager",
        job_id=args.job or "",
        contact_name=args.contact_name or "",
        contact_email=args.contact_email or "",
        platforms=_split_csv(args.platforms) or ["instagram", "linkedin"],
        goals=_split_csv(args.goals),
        audience=args.audience or "",
        tone=args.tone or "",
        brand_brief=args.brief or "",
    )
    svc.repo.add_engagement(eng)
    print(f"Created engagement: {_eng_line(eng)}")
    return 0


def cmd_engagements_show(args, svc: Services) -> int:
    eng = svc.repo.get_engagement(args.engagement_id)
    if not eng:
        print(f"Engagement not found: {args.engagement_id}", file=sys.stderr)
        return 1
    _emit(eng.model_dump(mode="json"))
    return 0


def cmd_engagements_accept(args, svc: Services) -> int:
    job = svc.repo.get_job(args.job_id)
    if not job:
        print(f"Job not found: {args.job_id}", file=sys.stderr)
        return 1
    platforms = _split_csv(args.platforms) or ["instagram", "linkedin"]
    eng = Engagement(
        company=job.company or job.title,
        role_title=job.title,
        job_id=job.id,
        platforms=platforms,
        brand_brief=job.description,
        goals=[],
        audience="",
        tone="",
    )
    svc.repo.add_engagement(eng)
    job.status = JobStatus.OFFER
    svc.repo.update_job(job)
    print(f"Engagement created from job: {_eng_line(eng)}")
    return 0


def cmd_engagements_connect(args, svc: Services) -> int:
    eng = svc.repo.get_engagement(args.engagement_id)
    if not eng:
        print(f"Engagement not found: {args.engagement_id}", file=sys.stderr)
        return 1
    state_path = ""
    if args.state:
        state_path = str(save_storage_state(svc.settings, args.platform, args.state))
    acct = connect_account(
        svc.repo, eng, args.platform,
        storage_state_path=state_path, handle=args.handle or "", url=args.url or "",
    )
    print(f"{'Connected' if acct.connected else 'Registered'}: {acct.platform} "
          f"(connected={acct.connected}, state={acct.storage_state_path or '-'})")
    return 0


def cmd_engagements_login(args, svc: Services) -> int:
    eng = svc.repo.get_engagement(args.engagement_id)
    if not eng:
        print(f"Engagement not found: {args.engagement_id}", file=sys.stderr)
        return 1
    try:
        out = capture_login_interactive(svc.settings, args.platform, args.out)
    except Exception as exc:
        print(f"Interactive login unavailable: {exc}", file=sys.stderr)
        print("On a headless server, capture storage_state on your own machine and use "
              "'engagements connect --state PATH'.", file=sys.stderr)
        return 1
    acct = connect_account(svc.repo, eng, args.platform, storage_state_path=str(out), handle=args.handle or "")
    print(f"Connected {acct.platform} with session saved to {out}")
    return 0


def cmd_trends(args, svc: Services) -> int:
    eng = svc.repo.get_engagement(args.engagement_id)
    if not eng:
        print(f"Engagement not found: {args.engagement_id}", file=sys.stderr)
        return 1
    report = research_trends(svc.llm, eng, svc.web_search)
    if args.json:
        _emit({"summary": report.summary, "opportunities": report.opportunities,
               "content_ideas": report.content_ideas,
               "sources": [s.__dict__ for s in report.sources]})
        return 0
    print(report.to_markdown())
    return 0


def cmd_social_plan(args, svc: Services) -> int:
    eng = svc.repo.get_engagement(args.engagement_id)
    if not eng:
        print(f"Engagement not found: {args.engagement_id}", file=sys.stderr)
        return 1
    trend = research_trends(svc.llm, eng, svc.web_search) if args.with_trends else None
    plan = plan_week(svc.llm, eng, week_start=args.week_start, days=args.days, per_day=args.per_day, trend_report=trend)
    svc.repo.save_content_plan(plan)
    if args.json:
        _emit(plan.model_dump(mode="json"))
        return 0
    print(f"Content plan [{plan.id}] saved for {eng.company}.")
    print(plan_preview(plan))
    print(f"\nPublish with: python -m freelancer social publish {plan.id}")
    return 0


def cmd_social_show(args, svc: Services) -> int:
    plan = svc.repo.get_content_plan(args.plan_id)
    if not plan:
        print(f"Plan not found: {args.plan_id}", file=sys.stderr)
        return 1
    if args.json:
        _emit(plan.model_dump(mode="json"))
        return 0
    print(plan_preview(plan))
    return 0


def cmd_social_publish(args, svc: Services) -> int:
    plan = svc.repo.get_content_plan(args.plan_id)
    if not plan:
        print(f"Plan not found: {args.plan_id}", file=sys.stderr)
        return 1
    eng = svc.repo.get_engagement(plan.engagement_id)
    if not eng:
        print(f"Engagement not found: {plan.engagement_id}", file=sys.stderr)
        return 1
    if not args.approve and not svc.settings.auto_post:
        task_id = request_publish_approval(svc.human, eng, plan)
        print(f"Approval required. Created task [{task_id}].")
        print(f"Approve with: python -m freelancer tasks resolve {task_id} --approve")
        return 0
    logs = publish_plan(svc.repo, eng, plan, build_poster(svc.settings), svc.human)
    if args.json:
        _emit([l.model_dump(mode="json") for l in logs])
        return 0
    if not logs:
        print("Nothing published (no connected accounts). See tasks for login handoffs.")
        return 0
    for log in logs:
        print(f"  {log.platform}: {log.status} {log.url or log.error}")
    return 0


def cmd_agent_run(args, svc: Services) -> int:
    from .agent import run_agent, workflow_prompt

    prompt = workflow_prompt(args.workflow, message=args.message or "")
    if not prompt:
        print("Provide --message for a custom workflow.", file=sys.stderr)
        return 1
    print(f"Running agent workflow '{args.workflow}' ...\n")
    result = run_agent(svc.settings, prompt, max_iterations=args.max_iterations)
    if result.error:
        print(f"Agent error: {result.error}", file=sys.stderr)
        return 1
    print(result.text or "(agent finished with no final message)")
    return 0


def cmd_agent_workflows(args, svc: Services) -> int:
    from .agent import WORKFLOWS

    for name in list(WORKFLOWS) + ["custom"]:
        print(name)
    return 0


def cmd_daemon(args, svc: Services) -> int:
    from .daemon import run_daemon

    return run_daemon(
        svc.settings,
        interval_seconds=args.interval,
        once=args.once,
        workflows=_split_csv(args.workflows) or None,
    )


def cmd_dashboard(args, svc: Services) -> int:
    from .dashboard import serve

    serve(svc.settings, host=args.host, port=args.port)
    return 0


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="freelancer", description="Autonomous freelance agent (social media manager).")
    parser.add_argument("--root", help="Project root (defaults to the repo root).")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_json(p):
        p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")

    p = sub.add_parser("init", help="Initialise data directories.")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("status", help="Show a summary of everything.")
    add_json(p)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("config", help="Show configuration (secrets masked).")
    p.set_defaults(func=cmd_config)

    # persona
    pp = sub.add_parser("persona", help="Inspect your persona and CV.")
    psub = pp.add_subparsers(dest="persona_cmd", required=True)
    p = psub.add_parser("show", help="Show the structured profile.")
    p.set_defaults(func=cmd_persona_show)
    p = psub.add_parser("cv", help="Print the master CV.")
    p.set_defaults(func=cmd_persona_cv)

    # jobs
    jp = sub.add_parser("jobs", help="Discover and manage job leads.")
    jsub = jp.add_subparsers(dest="jobs_cmd", required=True)
    p = jsub.add_parser("search", help="Search for jobs and ingest new ones.")
    p.add_argument("--query", action="append", help="Query (repeatable).")
    p.add_argument("--location", default="")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--provider", choices=["remote", "tavily", "file", "demo"])
    add_json(p)
    p.set_defaults(func=cmd_jobs_search)
    p = jsub.add_parser("list", help="List stored jobs.")
    p.add_argument("--status", choices=[s.value for s in JobStatus])
    p.add_argument("--limit", type=int, default=100)
    add_json(p)
    p.set_defaults(func=cmd_jobs_list)
    p = jsub.add_parser("show", help="Show one job.")
    p.add_argument("job_id")
    p.set_defaults(func=cmd_jobs_show)
    p = jsub.add_parser("shortlist", help="Mark a job shortlisted.")
    p.add_argument("job_id")
    p.set_defaults(func=cmd_jobs_shortlist)

    # apply
    p = sub.add_parser("apply", help="Prepare and submit/route an application for a job.")
    p.add_argument("job_id")
    add_json(p)
    p.set_defaults(func=cmd_apply)

    ap = sub.add_parser("applications", help="Inspect applications.")
    asub = ap.add_subparsers(dest="applications_cmd", required=True)
    p = asub.add_parser("list", help="List applications.")
    p.add_argument("--status", choices=[s.value for s in ApplicationStatus])
    add_json(p)
    p.set_defaults(func=cmd_applications_list)
    p = asub.add_parser("show", help="Show one application.")
    p.add_argument("app_id")
    p.set_defaults(func=cmd_applications_show)

    # inbox
    ip = sub.add_parser("inbox", help="Check and triage email.")
    isub = ip.add_subparsers(dest="inbox_cmd", required=True)
    p = isub.add_parser("check", help="Fetch, classify and draft replies.")
    p.add_argument("--limit", type=int, default=25)
    add_json(p)
    p.set_defaults(func=cmd_inbox_check)
    p = isub.add_parser("list", help="List emails.")
    p.add_argument("--all", action="store_true", help="Include handled emails.")
    p.add_argument("--limit", type=int, default=50)
    add_json(p)
    p.set_defaults(func=cmd_inbox_list)

    # tasks
    tp = sub.add_parser("tasks", help="Human-in-the-loop tasks.")
    tsub = tp.add_subparsers(dest="tasks_cmd", required=True)
    p = tsub.add_parser("list", help="List human tasks.")
    p.add_argument("--all", action="store_true", help="Include resolved tasks.")
    p.add_argument("--kind")
    add_json(p)
    p.set_defaults(func=cmd_tasks_list)
    p = tsub.add_parser("show", help="Show one task.")
    p.add_argument("task_id")
    p.set_defaults(func=cmd_tasks_show)
    p = tsub.add_parser("add", help="Create a human task (used by the agent).")
    p.add_argument("--kind", default="other")
    p.add_argument("--title", required=True)
    p.add_argument("--detail", default="")
    p.add_argument("--priority", default="normal", choices=["low", "normal", "high"])
    p.add_argument("--payload", help="JSON payload.")
    p.set_defaults(func=cmd_tasks_add)
    p = tsub.add_parser("resolve", help="Resolve a human task.")
    p.add_argument("task_id")
    p.add_argument("--approve", action="store_true")
    p.add_argument("--reject", action="store_true")
    p.add_argument("--recipient", help="Recipient email for an application.")
    p.add_argument("--body", help="Reply body override.")
    p.add_argument("--state", help="Path to a Playwright storage_state JSON.")
    p.add_argument("--handle", help="Account handle.")
    p.add_argument("--note", help="Free-form resolution note.")
    p.set_defaults(func=cmd_tasks_resolve)

    # engagements
    ep = sub.add_parser("engagements", help="Client engagements (jobs you won).")
    esub = ep.add_subparsers(dest="engagements_cmd", required=True)
    p = esub.add_parser("list", help="List engagements.")
    add_json(p)
    p.set_defaults(func=cmd_engagements_list)
    p = esub.add_parser("add", help="Create an engagement manually.")
    p.add_argument("--company", required=True)
    p.add_argument("--role", default="Social Media Manager")
    p.add_argument("--job")
    p.add_argument("--platforms", help="Comma-separated platforms.")
    p.add_argument("--goals", help="Comma-separated goals.")
    p.add_argument("--audience", default="")
    p.add_argument("--tone", default="")
    p.add_argument("--brief", default="")
    p.add_argument("--contact-name", dest="contact_name", default="")
    p.add_argument("--contact-email", dest="contact_email", default="")
    p.set_defaults(func=cmd_engagements_add)
    p = esub.add_parser("show", help="Show one engagement.")
    p.add_argument("engagement_id")
    p.set_defaults(func=cmd_engagements_show)
    p = esub.add_parser("accept", help="Create an engagement from a won job.")
    p.add_argument("job_id")
    p.add_argument("--platforms", help="Comma-separated platforms.")
    p.set_defaults(func=cmd_engagements_accept)
    p = esub.add_parser("connect", help="Attach a saved login session to a platform.")
    p.add_argument("engagement_id")
    p.add_argument("--platform", required=True)
    p.add_argument("--state", help="Path to a Playwright storage_state JSON.")
    p.add_argument("--handle", default="")
    p.add_argument("--url", default="")
    p.set_defaults(func=cmd_engagements_connect)
    p = esub.add_parser("login", help="Open a browser to log in interactively (desktop).")
    p.add_argument("engagement_id")
    p.add_argument("--platform", required=True)
    p.add_argument("--out")
    p.add_argument("--handle", default="")
    p.set_defaults(func=cmd_engagements_login)

    # trends
    p = sub.add_parser("trends", help="Research trends for an engagement.")
    p.add_argument("engagement_id")
    add_json(p)
    p.set_defaults(func=cmd_trends)

    # social
    sp = sub.add_parser("social", help="Plan and publish social content.")
    ssub = sp.add_subparsers(dest="social_cmd", required=True)
    p = ssub.add_parser("plan", help="Build a content calendar.")
    p.add_argument("engagement_id")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--per-day", dest="per_day", type=int, default=1)
    p.add_argument("--week-start", dest="week_start")
    p.add_argument("--with-trends", dest="with_trends", action="store_true")
    add_json(p)
    p.set_defaults(func=cmd_social_plan)
    p = ssub.add_parser("show", help="Show a content plan.")
    p.add_argument("plan_id")
    add_json(p)
    p.set_defaults(func=cmd_social_show)
    p = ssub.add_parser("publish", help="Publish a plan (approval-gated).")
    p.add_argument("plan_id")
    p.add_argument("--approve", action="store_true")
    add_json(p)
    p.set_defaults(func=cmd_social_publish)

    # agent
    ag = sub.add_parser("agent", help="Run the autonomous agent.")
    agsub = ag.add_subparsers(dest="agent_cmd", required=True)
    p = agsub.add_parser("run", help="Run a workflow.")
    p.add_argument("--workflow", required=True)
    p.add_argument("--message", help="Message for the custom workflow.")
    p.add_argument("--max-iterations", dest="max_iterations", type=int)
    p.set_defaults(func=cmd_agent_run)
    p = agsub.add_parser("workflows", help="List available workflows.")
    p.set_defaults(func=cmd_agent_workflows)

    # daemon
    p = sub.add_parser("daemon", help="Run the autonomous scheduler loop.")
    p.add_argument("--interval", type=int, default=3600, help="Seconds between cycles.")
    p.add_argument("--once", action="store_true", help="Run one cycle then exit.")
    p.add_argument("--workflows", help="Comma-separated workflows to run each cycle.")
    p.set_defaults(func=cmd_daemon)

    # dashboard
    p = sub.add_parser("dashboard", help="Serve the web dashboard.")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_dashboard)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = Settings.load(args.root)
    svc = Services(settings)
    try:
        return args.func(args, svc)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
