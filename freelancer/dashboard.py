"""Web control room for the freelance agent.

Serves a single-page UI plus a JSON API.  Includes:

* HTTP Basic auth (``APP_PASSWORD``) so it is safe to expose on Render.
* Real browser login sessions streamed to the page (noVNC) with a screenshot
  fallback, so the human logs in themselves.
* Design studio, content plans, job search, inbox, clients and approvals.
* A WebSocket proxy so noVNC works through Render's single exposed port.
"""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from .ads import build_ad_brief, create_ads_task
from .apply import apply_to_job, resolve_application_task
from .browser import get_browser_manager
from .config import Settings
from .design import BrandKit, save_design
from .email_triage import process_inbox, resolve_email_task
from .models import (
    ContentStatus,
    Engagement,
    EngagementStatus,
    HumanTaskKind,
    JobStatus,
    SocialAccount,
    utcnow,
)
from .persona import load_persona
from .search import build_provider, search_and_ingest
from .services import Services
from .social import build_poster, connect_account, plan_week, publish_plan
from .trends import research_trends

BASE = Settings.load()
BASE.ensure_dirs()

_VNC_TOKEN = secrets.token_urlsafe(24)
_RUNS: dict[str, dict[str, Any]] = {}

UI_DIR = Path(__file__).parent / "ui"

WORKFLOW_PROMPTS = {
    "daily": (
        "Run my daily routine end to end. Search for new freelance social media "
        "manager roles, prepare applications for the strongest matches, check my "
        "inbox and update application statuses, and advance every active client "
        "(trend research, content plan, designs). File human tasks for anything "
        "that needs me. Finish with a short report of what you did and what needs me."
    ),
    "jobs": (
        "Search for new freelance social media manager roles and prepare tailored "
        "applications for the best matches. File approval tasks where a human is needed."
    ),
    "inbox": (
        "Check my inbox, triage every message, draft replies, update application "
        "statuses and file approvals for anything you want to send."
    ),
    "clients": (
        "Advance every active client: research fresh trends, plan the next content "
        "week, generate on-brand designs, and file publish/login tasks as needed."
    ),
}


# ---------------------------------------------------------------------------
# auth
# ---------------------------------------------------------------------------
class BasicAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if not BASE.auth_enabled or request.url.path in {"/healthz"}:
            return await call_next(request)
        header = request.headers.get("authorization", "")
        ok = False
        if header.startswith("Basic "):
            try:
                user, pwd = base64.b64decode(header[6:]).decode().split(":", 1)
                ok = secrets.compare_digest(user, BASE.app_username) and secrets.compare_digest(
                    pwd, BASE.app_password or ""
                )
            except Exception:
                ok = False
        if ok:
            return await call_next(request)
        return Response(
            "Authentication required",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="Freelance Agent"'},
        )


app = FastAPI(title="Freelance Agent", version="0.2.0")
app.add_middleware(BasicAuthMiddleware)

if BASE.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in BASE.cors_origins.split(",") if o.strip()],
        allow_methods=["*"],
        allow_headers=["*"],
    )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _profile_dict(settings: Settings) -> dict[str, Any]:
    try:
        return load_persona(settings.profile_path).model_dump(mode="json")
    except Exception:
        return {}


def _profile_raw(settings: Settings) -> str:
    path = settings.profile_path
    return path.read_text() if path.exists() else ""


def _ensure_workspace(svc: Services, settings: Settings) -> Engagement:
    for eng in svc.repo.list_engagements():
        if (eng.notes or "").startswith("workspace"):
            return eng
    profile = _profile_dict(settings)
    eng = Engagement(
        company="My workspace",
        role_title="Social Media Manager",
        platforms=list(settings.social_platforms.keys()),
        notes="workspace",
        brand_brief=profile.get("headline", "") or "Social media management",
        audience=profile.get("summary", ""),
        tone="clear, warm, specific",
        brand={
            "primary": "#6C5CE7",
            "secondary": "#00D2FF",
            "accent": "#FFE66D",
            "handle": profile.get("website", "") or profile.get("linkedin", ""),
        },
    )
    svc.repo.add_engagement(eng)
    return eng


def _designs(settings: Settings) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        paths = sorted(settings.designs_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return items
    for meta_path in paths[:30]:
        try:
            meta = json.loads(meta_path.read_text())
        except Exception:
            continue
        name = meta.get("filename") or ""
        if name and (settings.designs_dir / name).exists():
            meta["url"] = f"/media/designs/{name}"
            items.append(meta)
    return items


def _state(settings: Settings) -> dict[str, Any]:
    svc = Services(settings)
    workspace = _ensure_workspace(svc, settings)
    engagements = svc.repo.list_engagements()
    accounts: list[dict[str, Any]] = []
    for eng in engagements:
        for acct in eng.accounts:
            item = acct.model_dump(mode="json")
            item["engagement_id"] = eng.id
            item["engagement_company"] = eng.company
            accounts.append(item)

    tasks = [t.model_dump(mode="json") for t in svc.repo.list_human_tasks(status="open", limit=100)]
    jobs = [j.model_dump(mode="json") for j in svc.repo.list_jobs(limit=60)]
    applications = [a.model_dump(mode="json") for a in svc.repo.list_applications(limit=60)]
    emails = [m.model_dump(mode="json") for m in svc.repo.list_emails(limit=60)]
    plans = [p.model_dump(mode="json") for p in svc.repo.list_content_plans(limit=20)]
    posts = [p.model_dump(mode="json") for p in svc.repo.list_post_logs(limit=20)]

    platforms = {
        key: {
            "label": cfg.get("label", key),
            "color": cfg.get("color", "#7c5cff"),
            "glyph": cfg.get("glyph", key[:1].upper()),
        }
        for key, cfg in settings.social_platforms.items()
    }

    return {
        "counts": svc.repo.counts(),
        "profile": _profile_dict(settings),
        "profile_raw": _profile_raw(settings),
        "workspace_id": workspace.id,
        "engagements": [e.model_dump(mode="json") for e in engagements],
        "accounts": accounts,
        "tasks": tasks,
        "jobs": jobs,
        "applications": applications,
        "emails": emails,
        "plans": plans,
        "posts": posts,
        "designs": _designs(settings),
        "platforms": platforms,
        "onboarding": settings.onboarding(),
        "settings_status": {
            "llm": bool(settings.llm_api_key),
            "tavily": bool(settings.tavily_api_key),
            "email": bool(settings.smtp_host and settings.smtp_user),
            "auto_post": settings.auto_post,
            "auto_submit": settings.auto_submit_applications,
            "auto_reply": settings.auto_reply_emails,
            "auth": settings.auth_enabled,
            "on_render": settings.on_render,
            "data_dir": str(settings.data_dir),
            "llm_model": settings.llm_model,
            "llm_base_url": settings.llm_base_url or "",
            "email_address": settings.email_address,
            "smtp_host": settings.smtp_host,
            "smtp_user": settings.smtp_user,
            "imap_host": settings.imap_host,
            "imap_user": settings.imap_user,
        },
    }


def _vnc_info(settings: Settings) -> dict[str, Any]:
    enabled = bool(settings.novnc_path) and (Path(settings.novnc_path) / "vnc.html").exists()
    viewer = ""
    if enabled:
        # noVNC resolves ``path`` relative to /novnc/, so step up to /vnc/ws.
        path = quote(f"../vnc/ws?token={_VNC_TOKEN}", safe="")
        viewer = f"/novnc/vnc.html?autoconnect=1&resize=scale&path={path}"
    return {"enabled": enabled, "viewer_url": viewer}


# ---------------------------------------------------------------------------
# pages & static
# ---------------------------------------------------------------------------
app.mount("/static", StaticFiles(directory=str(UI_DIR)), name="static")
app.mount("/media/designs", StaticFiles(directory=str(BASE.designs_dir)), name="designs")
app.mount("/media/generated", StaticFiles(directory=str(BASE.generated_dir)), name="generated")
if Path(BASE.novnc_path, "vnc.html").exists():
    app.mount("/novnc", StaticFiles(directory=BASE.novnc_path, html=True), name="novnc")


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    return {"ok": True, "service": "freelance-agent"}


@app.get("/")
def index():
    return FileResponse(UI_DIR / "index.html")


# ---------------------------------------------------------------------------
# state & vnc
# ---------------------------------------------------------------------------
@app.get("/api/state")
def api_state() -> dict[str, Any]:
    return _state(Settings.load())


@app.get("/api/vnc")
def api_vnc() -> dict[str, Any]:
    return _vnc_info(Settings.load())


@app.websocket("/vnc/ws")
async def vnc_proxy(ws: WebSocket) -> None:
    if ws.query_params.get("token") != _VNC_TOKEN:
        await ws.close(code=4401)
        return
    await ws.accept()
    try:
        import websockets

        async with websockets.connect(BASE.vnc_ws_url, max_size=None, open_timeout=10) as upstream:

            async def client_to_upstream() -> None:
                while True:
                    message = await ws.receive()
                    if message["type"] == "websocket.disconnect":
                        break
                    if message.get("bytes") is not None:
                        await upstream.send(message["bytes"])
                    elif message.get("text") is not None:
                        await upstream.send(message["text"])

            async def upstream_to_client() -> None:
                async for message in upstream:
                    if isinstance(message, bytes):
                        await ws.send_bytes(message)
                    else:
                        await ws.send_text(message)

            await asyncio.gather(client_to_upstream(), upstream_to_client())
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# accounts / login
# ---------------------------------------------------------------------------
@app.post("/api/accounts/login")
def api_login(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    manager = get_browser_manager(settings)
    try:
        session = manager.start_login(payload.get("platform", ""), payload.get("engagement_id", ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    return {"session_id": session.id}


@app.get("/api/accounts/session/{session_id}")
def api_session(session_id: str) -> dict[str, Any]:
    manager = get_browser_manager(Settings.load())
    session = manager.get(session_id)
    if session is None:
        raise HTTPException(404, "session not found")
    return session.snapshot()


@app.get("/api/accounts/session/{session_id}/frame")
def api_session_frame(session_id: str) -> Response:
    manager = get_browser_manager(Settings.load())
    frame = manager.frame(session_id)
    if frame is None:
        raise HTTPException(404, "no frame yet")
    return Response(content=frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/accounts/session/{session_id}/capture")
def api_session_capture(session_id: str) -> dict[str, Any]:
    manager = get_browser_manager(Settings.load())
    return {"ok": manager.capture(session_id)}


@app.post("/api/accounts/session/{session_id}/close")
def api_session_close(session_id: str) -> dict[str, Any]:
    manager = get_browser_manager(Settings.load())
    return {"ok": manager.close(session_id)}


@app.post("/api/accounts/connect")
def api_connect(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    manager = get_browser_manager(settings)
    session = manager.get(payload.get("session_id", ""))
    if session is None or session.state != "connected" or not session.storage_state_path:
        raise HTTPException(400, "Login is not complete yet.")
    engagement = svc.repo.get_engagement(payload.get("engagement_id", "")) or _ensure_workspace(svc, settings)
    acct = connect_account(
        svc.repo, engagement, payload["platform"],
        storage_state_path=session.storage_state_path, handle=session.handle,
    )
    acct.status = "session saved"
    acct.last_checked = utcnow()
    acct.login_session_id = session.id
    svc.repo.update_engagement(engagement)
    for task in svc.repo.list_human_tasks(status="open", limit=200):
        if (
            task.kind == HumanTaskKind.LOGIN_HANDOFF.value
            and task.payload.get("engagement_id") == engagement.id
            and task.payload.get("platform") == payload["platform"]
        ):
            svc.repo.resolve_human_task(task.id, {"connected": True})
    return {"ok": True, "account": acct.model_dump(mode="json")}


@app.post("/api/accounts/upload")
def api_upload(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    state = payload.get("state")
    platform = payload.get("platform", "")
    if not isinstance(state, dict) or "cookies" not in state:
        raise HTTPException(400, "Not a valid Playwright storage_state (missing 'cookies').")
    if platform not in settings.social_platforms:
        raise HTTPException(400, f"Unknown platform: {platform}")
    settings.ensure_dirs()
    path = settings.storage_states_dir / f"{platform}.json"
    path.write_text(json.dumps(state))
    try:
        import os

        os.chmod(path, 0o600)
    except OSError:
        pass
    engagement = svc.repo.get_engagement(payload.get("engagement_id", "")) or _ensure_workspace(svc, settings)
    acct = connect_account(svc.repo, engagement, platform, storage_state_path=str(path))
    acct.status = "session uploaded"
    acct.last_checked = utcnow()
    svc.repo.update_engagement(engagement)
    return {"ok": True, "account": acct.model_dump(mode="json")}


@app.post("/api/accounts/test")
def api_test(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    engagement = svc.repo.get_engagement(payload.get("engagement_id", ""))
    if engagement is None:
        raise HTTPException(404, "engagement not found")
    acct = engagement.account_for(payload.get("platform", ""))
    if acct is None:
        raise HTTPException(404, "account not connected")
    result = get_browser_manager(settings).test_account(acct)
    svc.repo.update_engagement(engagement)
    return result


@app.post("/api/accounts/disconnect")
def api_disconnect(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    engagement = svc.repo.get_engagement(payload.get("engagement_id", ""))
    if engagement is None:
        raise HTTPException(404, "engagement not found")
    acct = engagement.account_for(payload.get("platform", ""))
    if acct is None:
        raise HTTPException(404, "account not connected")
    get_browser_manager(settings).disconnect(acct)
    svc.repo.update_engagement(engagement)
    return {"ok": True}


@app.post("/api/accounts/composer")
def api_composer(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    engagement = svc.repo.get_engagement(payload.get("engagement_id", ""))
    if engagement is None:
        raise HTTPException(404, "engagement not found")
    acct = engagement.account_for(payload.get("platform", ""))
    if acct is None or not acct.connected:
        raise HTTPException(400, "Connect the account first.")
    try:
        session = get_browser_manager(settings).start_composer(
            payload["platform"], acct,
            engagement_id=engagement.id,
            caption=payload.get("caption", ""),
            image_path=payload.get("image_path", ""),
        )
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    return {"session_id": session.id}


# ---------------------------------------------------------------------------
# tasks
# ---------------------------------------------------------------------------
@app.post("/api/tasks/{task_id}/resolve")
def api_resolve_task(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    task = svc.repo.get_human_task(task_id)
    if task is None:
        raise HTTPException(404, "task not found")

    resolution = {
        "approve": payload.get("approve", False),
        "reject": payload.get("reject", False),
        "recipient": payload.get("recipient", ""),
        "body": payload.get("body", ""),
        "note": payload.get("note", ""),
    }

    if task.payload.get("application_id") or task.related_type == "application":
        return resolve_application_task(svc.repo, settings, svc.email, task.id, resolution)

    if task.related_type == "email" or task.payload.get("email_id"):
        return resolve_email_task(svc.repo, settings, svc.email, task.id, resolution)

    if task.kind == HumanTaskKind.LOGIN_HANDOFF.value:
        svc.repo.resolve_human_task(task.id, {"note": payload.get("note") or "resolved"})
        return {"ok": True, "note": "Connect the account in Accounts to finish."}

    if task.related_type == "content_plan" and (resolution["approve"] or resolution["reject"]):
        plan_id = task.payload.get("plan_id")
        plan = svc.repo.get_content_plan(plan_id) if plan_id else None
        if plan is None:
            raise HTTPException(404, "content plan not found")
        if resolution["reject"]:
            svc.repo.resolve_human_task(task.id, {"decision": "rejected"})
            return {"ok": True, "decision": "rejected"}
        engagement = svc.repo.get_engagement(plan.engagement_id)
        logs = publish_plan(
            svc.repo, engagement, plan,
            build_poster(settings, mode=payload.get("mode", "dry_run")), svc.human,
        )
        svc.repo.resolve_human_task(task.id, {"decision": "approved"})
        return {"ok": True, "decision": "published", "logs": [l.model_dump(mode="json") for l in logs]}

    svc.repo.resolve_human_task(task.id, resolution or {"note": "resolved"})
    return {"ok": True, "task_id": task.id}


# ---------------------------------------------------------------------------
# agent
# ---------------------------------------------------------------------------
@app.post("/api/agent/run")
def api_agent_run(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    if not settings.llm_api_key:
        raise HTTPException(400, "Set an LLM key in Settings first.")
    workflow = payload.get("workflow", "daily")
    prompt = WORKFLOW_PROMPTS.get(workflow, WORKFLOW_PROMPTS["daily"])
    _RUNS[workflow] = {"status": "running", "started_at": utcnow(), "text": "", "error": ""}

    def work() -> None:
        try:
            from .agent import run_agent

            result = run_agent(settings, prompt, max_iterations=settings.max_agent_iterations)
            text = getattr(result, "text", None) or getattr(result, "final_message", None) or str(result)
            _RUNS[workflow] = {"status": "done", "started_at": _RUNS[workflow]["started_at"], "text": text, "error": ""}
        except Exception as exc:  # pragma: no cover - live model
            _RUNS[workflow] = {
                "status": "error", "started_at": _RUNS.get(workflow, {}).get("started_at", utcnow()),
                "text": "", "error": str(exc)[:600],
            }

    threading.Thread(target=work, daemon=True).start()
    return {"ok": True, "workflow": workflow}


@app.get("/api/agent/status")
def api_agent_status() -> dict[str, Any]:
    return _RUNS


# ---------------------------------------------------------------------------
# studio
# ---------------------------------------------------------------------------
@app.post("/api/design")
def api_design(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    engagement = svc.repo.get_engagement(payload.get("engagement_id", "")) if payload.get("engagement_id") else None
    brand = BrandKit.from_engagement(engagement)
    for key in ("primary", "secondary", "accent", "handle"):
        if payload.get(key):
            setattr(brand, key, payload[key])
    result = save_design(
        settings,
        headline=payload.get("headline", "Your headline"),
        subtext=payload.get("subtext", ""),
        template=payload.get("template", "announcement"),
        size=payload.get("size", "square"),
        brand=brand,
        eyebrow=payload.get("eyebrow", ""),
        cta=payload.get("cta", ""),
    )
    return result


@app.post("/api/content/plan")
def api_content_plan(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    engagement = svc.repo.get_engagement(payload.get("engagement_id", "")) or _ensure_workspace(svc, settings)
    trend = None
    if payload.get("with_trends"):
        try:
            trend = research_trends(svc.llm, engagement, svc.web_search)
        except Exception:
            trend = None
    plan = plan_week(svc.llm, engagement, days=int(payload.get("days", 7)), trend_report=trend)
    svc.repo.save_content_plan(plan)
    return plan.model_dump(mode="json")


@app.post("/api/content/publish")
def api_content_publish(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    plan = svc.repo.get_content_plan(payload.get("plan_id", ""))
    if plan is None:
        raise HTTPException(404, "plan not found")
    engagement = svc.repo.get_engagement(plan.engagement_id)
    if engagement is None:
        raise HTTPException(404, "engagement not found")
    mode = payload.get("mode", "dry_run")
    logs = publish_plan(svc.repo, engagement, plan, build_poster(settings, mode=mode), svc.human)
    return {"ok": True, "logs": [l.model_dump(mode="json") for l in logs]}


# ---------------------------------------------------------------------------
# jobs / inbox / clients / trends / ads
# ---------------------------------------------------------------------------
@app.post("/api/jobs/search")
def api_jobs_search(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    raw = payload.get("queries", "") or ""
    queries = [q.strip() for q in raw.split("|") if q.strip()] or settings.job_search_queries
    try:
        provider = build_provider(settings, svc.llm)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc))
    raw_location = _profile_dict(settings).get("location", "")
    location = "Remote" if "remote" in raw_location.lower() else raw_location.split("(")[0].strip()
    location = location or "Remote"
    added, total = search_and_ingest(provider, svc.repo, queries, location=location)
    return {"ok": True, "added": len(added), "found": total}


@app.post("/api/jobs/{job_id}/apply")
def api_job_apply(job_id: str) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    job = svc.repo.get_job(job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    app_obj = apply_to_job(svc.repo, settings, svc.llm, job, svc.human, svc.email)
    return app_obj.model_dump(mode="json")


@app.post("/api/jobs/{job_id}/shortlist")
def api_job_shortlist(job_id: str) -> dict[str, Any]:
    svc = Services(Settings.load())
    job = svc.repo.get_job(job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    job.status = JobStatus.SHORTLISTED
    svc.repo.update_job(job)
    return {"ok": True}


@app.post("/api/inbox/check")
def api_inbox_check() -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    try:
        return process_inbox(svc.repo, settings, svc.llm, svc.email, svc.human)
    except Exception as exc:
        raise HTTPException(400, f"Inbox check failed: {exc}")


@app.post("/api/engagements")
def api_create_engagement(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    platforms = payload.get("platforms", "")
    if isinstance(platforms, str):
        platforms = [p.strip() for p in platforms.split(",") if p.strip()]
    eng = Engagement(
        company=payload.get("company", "New client"),
        role_title=payload.get("role_title", "Social Media Manager"),
        platforms=platforms or ["instagram", "linkedin"],
        audience=payload.get("audience", ""),
        brand_brief=payload.get("brand_brief", ""),
        tone=payload.get("tone", ""),
        brand={"primary": "#6C5CE7", "secondary": "#00D2FF", "accent": "#FFE66D"},
    )
    svc.repo.add_engagement(eng)
    return eng.model_dump(mode="json")


@app.post("/api/trends")
def api_trends(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    engagement = svc.repo.get_engagement(payload.get("engagement_id", ""))
    if engagement is None:
        raise HTTPException(404, "engagement not found")
    report = research_trends(svc.llm, engagement, svc.web_search)
    return {
        "company": engagement.company,
        "summary": report.summary,
        "opportunities": report.opportunities,
        "content_ideas": report.content_ideas,
        "sources": [{"title": s.title, "url": s.url} for s in report.sources],
    }


@app.post("/api/ads/brief")
def api_ads_brief(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    svc = Services(settings)
    engagement = svc.repo.get_engagement(payload.get("engagement_id", ""))
    if engagement is None:
        raise HTTPException(404, "engagement not found")
    brief = build_ad_brief(
        engagement,
        objective=payload.get("objective", "awareness"),
        budget=payload.get("budget", ""),
        duration=payload.get("duration", "14 days"),
        audience=payload.get("audience", ""),
        notes=payload.get("notes", ""),
    )
    task_id = create_ads_task(svc.human, engagement, brief)
    return {**brief, "task_id": task_id}


# ---------------------------------------------------------------------------
# profile / settings / onboarding
# ---------------------------------------------------------------------------
@app.post("/api/profile")
def api_profile(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    path = settings.data_dir / "profile.yaml"
    source = path if path.exists() else settings.persona_dir / "profile.yaml"
    data = yaml.safe_load(source.read_text()) if source.exists() else {}
    data = data if isinstance(data, dict) else {}
    for key in (
        "name", "headline", "location", "timezone", "email", "phone", "website",
        "linkedin", "github", "portfolio", "summary", "availability", "hourly_rate",
        "skills", "tools", "services", "languages", "preferred_roles",
    ):
        if key in payload:
            data[key] = payload[key]
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return {"ok": True}


@app.post("/api/profile/yaml")
def api_profile_yaml(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    raw = payload.get("yaml", "")
    try:
        parsed = yaml.safe_load(raw)
    except Exception as exc:
        raise HTTPException(400, f"Invalid YAML: {exc}")
    if not isinstance(parsed, dict):
        raise HTTPException(400, "Profile YAML must be a mapping.")
    (settings.data_dir / "profile.yaml").write_text(raw)
    return {"ok": True}


@app.post("/api/settings")
def api_settings(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    allowed = {
        "llm_api_key", "llm_model", "llm_base_url", "tavily_api_key",
        "email_address", "email_sender_name", "email_delivery",
        "smtp_host", "smtp_port", "smtp_user", "smtp_password", "smtp_tls",
        "imap_host", "imap_port", "imap_user", "imap_password", "imap_folder",
        "auto_post", "auto_submit_applications", "auto_reply_emails",
    }
    updates = {k: v for k, v in payload.items() if k in allowed}
    settings.save_runtime(updates)
    return {"ok": True, "settings": settings.redacted()}


@app.post("/api/onboarding")
def api_onboarding(payload: dict[str, Any]) -> dict[str, Any]:
    settings = Settings.load()
    settings.set_onboarding({"complete": bool(payload.get("complete", True))})
    return {"ok": True}


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------
def serve(settings: Settings | None = None, host: str = "0.0.0.0", port: int = 8000) -> None:  # pragma: no cover
    import os

    import uvicorn

    if settings is not None:
        os.environ.setdefault("FREELANCER_ROOT", str(settings.root))
        os.environ.setdefault("FREELANCER_DATA_DIR", str(settings.data_dir))
    uvicorn.run(app, host=host, port=port, log_level="info")


def main(host: str = "0.0.0.0", port: int = 8000) -> None:  # pragma: no cover
    serve(None, host=host, port=port)


if __name__ == "__main__":  # pragma: no cover
    main()
