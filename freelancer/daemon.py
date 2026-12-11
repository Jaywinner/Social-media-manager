"""Autonomous scheduler loop.

Runs the agent's workflows on an interval: triage inbox, search for jobs, and
advance client engagements.  Each cycle surfaces any human tasks that are
blocking progress.  Use ``--once`` for a single cycle (handy for cron).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from .agent import run_agent, workflow_prompt
from .config import Settings
from .services import Services

DEFAULT_WORKFLOWS = ["inbox", "job_search", "engage"]


def _log(settings: Settings, message: str) -> None:
    settings.ensure_dirs()
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    line = f"{stamp} {message}"
    with open(settings.logs_dir / "daemon.log", "a") as fh:
        fh.write(line + "\n")


def run_cycle(settings: Settings, svc: Services, workflows: list[str]) -> list[dict]:
    results: list[dict] = []
    for workflow in workflows:
        prompt = workflow_prompt(workflow)
        result = run_agent(settings, prompt)
        status = "ok" if result.ok else f"error: {result.error}"
        _log(settings, f"[{workflow}] {status}")
        results.append({"workflow": workflow, "ok": result.ok, "text": result.text, "error": result.error})
    return results


def run_daemon(
    settings: Settings,
    interval_seconds: int = 3600,
    once: bool = False,
    workflows: list[str] | None = None,
) -> int:
    workflows = workflows or DEFAULT_WORKFLOWS
    svc = Services(settings)
    _log(settings, f"daemon start workflows={workflows} interval={interval_seconds}")
    print(f"Daemon started. Workflows: {', '.join(workflows)}. Interval: {interval_seconds}s.")
    try:
        while True:
            for res in run_cycle(settings, svc, workflows):
                print(f"  [{res['workflow']}] {'ok' if res['ok'] else res['error']}")
            open_tasks = svc.human.list_open()
            print(f"Open human tasks: {len(open_tasks)}")
            for task in open_tasks:
                print(f"  [{task.id}] ({task.kind}) {task.title}")
            if once:
                break
            time.sleep(interval_seconds)
    except KeyboardInterrupt:
        _log(settings, "daemon stopped")
        print("\nDaemon stopped.")
    return 0
