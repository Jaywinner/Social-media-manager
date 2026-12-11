"""Web dashboard for the freelance agent.

A small FastAPI app to watch the agent work and act as the human in the loop:
approve applications and replies, connect social accounts, and kick off
workflows.  Intended for local/LAN use behind your own auth.
"""

from __future__ import annotations

import html
import threading
from argparse import Namespace
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from .cli import cmd_tasks_resolve
from .config import Settings
from .services import Services
from .social import connect_account, save_storage_state

_RUNS: dict[str, dict[str, Any]] = {}


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def _badge(status: str) -> str:
    colors = {
        "new": "#2563eb", "shortlisted": "#7c3aed", "applied": "#0891b2",
        "interviewing": "#d97706", "offer": "#059669", "rejected": "#dc2626",
        "open": "#dc2626", "resolved": "#059669", "active": "#059669",
        "awaiting_human": "#d97706", "submitted": "#0891b2",
    }
    color = colors.get(str(status), "#6b7280")
    return f'<span class="badge" style="background:{color}">{_esc(status)}</span>'


def _section(title: str, body: str, subtitle: str = "") -> str:
    sub = f'<p class="sub">{_esc(subtitle)}</p>' if subtitle else ""
    return f'<section><h2>{_esc(title)}</h2>{sub}{body}</section>'


def _table(headers: list[str], rows: list[list[str]], empty: str = "Nothing here yet.") -> str:
    if not rows:
        return f'<p class="empty">{_esc(empty)}</p>'
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def render_index(settings: Settings) -> str:
    svc = Services(settings)
    counts = svc.repo.counts()
    tasks = svc.repo.list_human_tasks(status="open")
    jobs = svc.repo.list_jobs(limit=25)
    apps = svc.repo.list_applications(limit=25)
    engagements = svc.repo.list_engagements()
    posts = svc.repo.list_post_logs(limit=15)

    cards = "".join(
        f'<div class="card"><div class="num">{counts.get(k, 0)}</div><div class="lbl">{_esc(label)}</div></div>'
        for k, label in [
            ("jobs", "Jobs"), ("jobs_new", "New jobs"), ("applications", "Applications"),
            ("applications_submitted", "Submitted"), ("human_tasks_open", "Open tasks"),
            ("engagements_active", "Active clients"), ("emails", "Emails"),
        ]
    )

    task_rows = []
    for t in tasks:
        actions = (
            f'<button onclick="resolveTask(\'{_esc(t.id)}\',\'approve\')">Approve</button> '
            f'<button class="ghost" onclick="resolveTask(\'{_esc(t.id)}\',\'reject\')">Reject</button>'
        )
        task_rows.append([
            _esc(t.id), _badge(t.kind), _esc(t.title),
            f'<span class="detail">{_esc((t.detail or "")[:160])}</span>', actions,
        ])
    tasks_table = _table(["ID", "Kind", "Title", "Detail", "Actions"], task_rows, "No open human tasks. 🎉")

    job_rows = [[
        _esc(j.id), _esc(j.title), _esc(j.company), _esc(j.location), _esc(j.salary),
        _badge(j.status),
        f'<a href="{_esc(j.url)}" target="_blank" rel="noreferrer">link</a>' if j.url else "",
    ] for j in jobs]
    jobs_table = _table(["ID", "Title", "Company", "Location", "Salary", "Status", ""], job_rows)

    app_rows = [[
        _esc(a.id), _esc(a.job_id), _esc(a.recipient or "—"), _badge(a.status),
        _esc(a.cv_path.split("/")[-1] if a.cv_path else "—"),
    ] for a in apps]
    apps_table = _table(["ID", "Job", "Recipient", "Status", "CV"], app_rows)

    eng_rows = []
    for e in engagements:
        accts = ", ".join(f"{a.platform}{'✓' if a.connected else '·'}" for a in e.accounts) or "none"
        eng_rows.append([
            _esc(e.id), _esc(e.company), _esc(e.role_title), _esc(", ".join(e.platforms)),
            _esc(accts), _badge(e.status),
            f'<button onclick="connectAccount(\'{_esc(e.id)}\')">Connect</button>',
        ])
    eng_table = _table(["ID", "Company", "Role", "Platforms", "Accounts", "Status", ""], eng_rows)

    post_rows = [[_esc(p.platform), _badge(p.status), _esc(p.url or p.error), _esc(p.created_at)] for p in posts]
    posts_table = _table(["Platform", "Status", "URL / error", "When"], post_rows)

    workflow_buttons = "".join(
        f'<button onclick="runWorkflow(\'{_esc(wf)}\')">{_esc(label)}</button> '
        for wf, label in [
            ("job_search", "Find jobs"), ("inbox", "Check inbox"),
            ("engage", "Advance clients"), ("daily", "Run daily routine"),
        ]
    )

    body = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Freelance Agent</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
    margin: 0; background:#f6f7f9; color:#111827; }}
  header {{ background:#0f172a; color:#fff; padding:22px 28px; }}
  header h1 {{ margin:0; font-size:20px; letter-spacing:-0.01em; }}
  header p {{ margin:4px 0 0; color:#94a3b8; font-size:13px; }}
  main {{ max-width:1200px; margin:0 auto; padding:24px; }}
  .cards {{ display:grid; grid-template-columns:repeat(7,1fr); gap:12px; margin-bottom:20px; }}
  .card {{ background:#fff; border:1px solid #e5e7eb; border-radius:12px; padding:14px; }}
  .card .num {{ font-size:24px; font-weight:700; }}
  .card .lbl {{ color:#6b7280; font-size:12px; }}
  section {{ background:#fff; border:1px solid #e5e7eb; border-radius:12px; padding:18px; margin-bottom:18px; }}
  section h2 {{ margin:0 0 10px; font-size:15px; text-transform:uppercase; letter-spacing:.06em; color:#374151; }}
  .sub {{ margin:-4px 0 12px; color:#6b7280; font-size:13px; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th {{ text-align:left; color:#6b7280; font-weight:600; border-bottom:1px solid #e5e7eb; padding:8px 6px; }}
  td {{ border-bottom:1px solid #f1f2f4; padding:8px 6px; vertical-align:top; }}
  .badge {{ color:#fff; border-radius:999px; padding:2px 8px; font-size:11px; font-weight:600; }}
  .detail {{ color:#6b7280; }}
  .empty {{ color:#6b7280; font-size:13px; }}
  button {{ background:#2563eb; color:#fff; border:0; border-radius:8px; padding:7px 12px;
    font-size:13px; font-weight:600; cursor:pointer; }}
  button.ghost {{ background:#eef2ff; color:#3730a3; }}
  .toolbar {{ display:flex; gap:10px; flex-wrap:wrap; margin-bottom:18px; }}
  a {{ color:#2563eb; }}
  #runs {{ font-size:12px; color:#6b7280; }}
  @media (max-width:900px) {{ .cards {{ grid-template-columns:repeat(3,1fr); }} }}
</style></head>
<body>
<header>
  <h1>Freelance Agent — control room</h1>
  <p>Your autonomous social media manager. Approve, connect accounts, and watch it work.</p>
</header>
<main>
  <div class="cards">{cards}</div>
  <section><h2>Run a workflow</h2>
    <div class="toolbar">{workflow_buttons}</div>
    <div id="runs">Idle.</div>
  </section>
  {_section("Needs your attention", tasks_table, "Human-in-the-loop tasks blocking progress.")}
  {_section("Jobs", jobs_table)}
  {_section("Applications", apps_table)}
  {_section("Client engagements", eng_table, "Connect a platform with a saved login session (storage_state JSON).")}
  {_section("Recent posts", posts_table)}
</main>
<script>
async function resolveTask(id, decision) {{
  const payload = {{}}; payload[decision] = true;
  if (decision === 'approve') {{
    const r = prompt('Recipient email (leave blank to use existing):', '');
    if (r) payload.recipient = r;
  }}
  const res = await fetch('/api/tasks/' + id + '/resolve', {{
    method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify(payload)}});
  const data = await res.json();
  alert(JSON.stringify(data)); location.reload();
}}
async function runWorkflow(wf) {{
  document.getElementById('runs').textContent = 'Starting ' + wf + ' ...';
  await fetch('/api/agent/run', {{method:'POST', headers:{{'Content-Type':'application/json'}},
    body:JSON.stringify({{workflow: wf}})}});
  pollRuns();
}}
async function pollRuns() {{
  const res = await fetch('/api/agent/status'); const data = await res.json();
  document.getElementById('runs').textContent = Object.entries(data).map(
    ([k,v]) => k + ': ' + v.status + (v.error ? ' (' + v.error + ')' : '')).join(' · ') || 'Idle.';
  if (Object.values(data).some(v => v.status === 'running')) setTimeout(pollRuns, 3000);
  else location.reload();
}}
async function connectAccount(engId) {{
  const platform = prompt('Platform (instagram/linkedin/x/facebook/tiktok):', 'instagram');
  if (!platform) return;
  const state = prompt('Path to the storage_state JSON on the server:', '');
  const res = await fetch('/api/engagements/' + engId + '/connect', {{
    method:'POST', headers:{{'Content-Type':'application/json'}},
    body:JSON.stringify({{platform: platform, state: state || ''}})}});
  alert(JSON.stringify(await res.json())); location.reload();
}}
</script>
</body></html>"""
    return body


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="Freelance Agent", docs_url="/api/docs")

    def svc() -> Services:
        return Services(settings)

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return render_index(settings)

    @app.get("/api/status")
    def status() -> JSONResponse:
        s = svc()
        return JSONResponse({"counts": s.repo.counts(),
                             "open_tasks": [t.model_dump(mode="json") for t in s.human.list_open()]})

    @app.post("/api/tasks/{task_id}/resolve")
    async def resolve(task_id: str, request: Request) -> JSONResponse:
        body = await request.json()
        args = Namespace(
            task_id=task_id,
            approve=bool(body.get("approve")),
            reject=bool(body.get("reject")),
            recipient=body.get("recipient"),
            body=body.get("body"),
            state=body.get("state"),
            handle=body.get("handle"),
            note=body.get("note"),
        )
        code = cmd_tasks_resolve(args, svc())
        return JSONResponse({"ok": code == 0})

    @app.post("/api/engagements/{engagement_id}/connect")
    async def connect(engagement_id: str, request: Request) -> JSONResponse:
        body = await request.json()
        s = svc()
        eng = s.repo.get_engagement(engagement_id)
        if eng is None:
            return JSONResponse({"ok": False, "error": "engagement not found"}, status_code=404)
        platform = body.get("platform", "")
        state = body.get("state", "")
        state_path = ""
        if state:
            try:
                state_path = str(save_storage_state(settings, platform, state))
            except Exception as exc:
                return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        acct = connect_account(s.repo, eng, platform, storage_state_path=state_path,
                               handle=body.get("handle", ""))
        return JSONResponse({"ok": True, "platform": acct.platform, "connected": acct.connected})

    @app.post("/api/agent/run")
    async def run_agent_workflow(request: Request) -> JSONResponse:
        body = await request.json()
        workflow = body.get("workflow", "daily")

        def _run() -> None:
            from .agent import run_agent, workflow_prompt

            _RUNS[workflow] = {"status": "running", "started": datetime.now(timezone.utc).isoformat()}
            try:
                result = run_agent(settings, workflow_prompt(workflow))
                _RUNS[workflow] = {"status": "done" if result.ok else "error",
                                   "text": result.text, "error": result.error}
            except Exception as exc:  # pragma: no cover
                _RUNS[workflow] = {"status": "error", "error": str(exc)}

        threading.Thread(target=_run, daemon=True).start()
        return JSONResponse({"ok": True, "workflow": workflow, "status": "started"})

    @app.get("/api/agent/status")
    def agent_status() -> JSONResponse:
        return JSONResponse(_RUNS)

    return app


def serve(settings: Settings, host: str = "127.0.0.1", port: int = 8000) -> None:
    try:
        import uvicorn
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("uvicorn is required for the dashboard: pip install uvicorn") from exc
    app = create_app(settings)
    uvicorn.run(app, host=host, port=port, log_level="info")
