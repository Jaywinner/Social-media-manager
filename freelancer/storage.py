"""SQLite persistence for the freelance agent.

Each entity is stored as a JSON blob (``data`` column) alongside a handful of
indexed columns used for filtering.  This keeps the schema small while still
allowing efficient status queries from the daemon and dashboard.

A fresh connection is opened per operation so the repository is safe to share
between the CLI, the scheduler daemon and the web dashboard.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, TypeVar

from .models import (
    Application,
    ApplicationStatus,
    ContentPlan,
    EmailMessage,
    Engagement,
    HumanTask,
    HumanTaskStatus,
    Job,
    JobStatus,
    PostLog,
    utcnow,
)

T = TypeVar("T")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    hash TEXT UNIQUE,
    status TEXT,
    company TEXT,
    title TEXT,
    found_at TEXT,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS applications (
    id TEXT PRIMARY KEY,
    job_id TEXT,
    status TEXT,
    created_at TEXT,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS human_tasks (
    id TEXT PRIMARY KEY,
    status TEXT,
    kind TEXT,
    priority TEXT,
    created_at TEXT,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS engagements (
    id TEXT PRIMARY KEY,
    status TEXT,
    company TEXT,
    created_at TEXT,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS content_plans (
    id TEXT PRIMARY KEY,
    engagement_id TEXT,
    week_start TEXT,
    status TEXT,
    created_at TEXT,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS emails (
    id TEXT PRIMARY KEY,
    uid TEXT,
    folder TEXT,
    classification TEXT,
    handled INTEGER,
    created_at TEXT,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS post_logs (
    id TEXT PRIMARY KEY,
    engagement_id TEXT,
    platform TEXT,
    status TEXT,
    created_at TEXT,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_apps_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON human_tasks(status);
CREATE INDEX IF NOT EXISTS idx_emails_uid ON emails(uid);
CREATE INDEX IF NOT EXISTS idx_plans_engagement ON content_plans(engagement_id);
"""


class Repository:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    # ------------------------------------------------------------------
    # connection helpers
    # ------------------------------------------------------------------
    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    # ------------------------------------------------------------------
    # generic helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _insert(conn: sqlite3.Connection, table: str, columns: dict[str, Any], model: Any) -> None:
        columns = dict(columns)
        columns["data"] = model.model_dump_json()
        placeholders = ", ".join("?" for _ in columns)
        names = ", ".join(columns)
        conn.execute(
            f"INSERT INTO {table} ({names}) VALUES ({placeholders})",
            tuple(columns.values()),
        )

    @staticmethod
    def _replace(conn: sqlite3.Connection, table: str, columns: dict[str, Any], model: Any) -> None:
        columns = dict(columns)
        columns["data"] = model.model_dump_json()
        assignments = ", ".join(f"{k} = ?" for k in columns if k != "id")
        values = tuple(v for k, v in columns.items() if k != "id") + (model.id,)
        conn.execute(f"UPDATE {table} SET {assignments} WHERE id = ?", values)

    @staticmethod
    def _load(row: sqlite3.Row, model_cls: type[T]) -> T:
        return model_cls.model_validate_json(row["data"])  # type: ignore[attr-defined]

    # ------------------------------------------------------------------
    # jobs
    # ------------------------------------------------------------------
    def add_job(self, job: Job) -> bool:
        job.ensure_hash()
        with self._connect() as conn:
            try:
                self._insert(
                    conn,
                    "jobs",
                    {
                        "id": job.id,
                        "hash": job.hash,
                        "status": job.status,
                        "company": job.company,
                        "title": job.title,
                        "found_at": job.found_at,
                    },
                    job,
                )
                return True
            except sqlite3.IntegrityError:
                return False

    def update_job(self, job: Job) -> None:
        job.touch()
        with self._connect() as conn:
            self._replace(
                conn,
                "jobs",
                {
                    "id": job.id,
                    "hash": job.hash,
                    "status": job.status,
                    "company": job.company,
                    "title": job.title,
                    "found_at": job.found_at,
                },
                job,
            )

    def get_job(self, job_id: str) -> Job | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._load(row, Job) if row else None

    def find_job_by_hash(self, job_hash: str) -> Job | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE hash = ?", (job_hash,)).fetchone()
        return self._load(row, Job) if row else None

    def list_jobs(self, status: str | JobStatus | None = None, limit: int = 200) -> list[Job]:
        query = "SELECT * FROM jobs"
        params: tuple[Any, ...] = ()
        if status is not None:
            query += " WHERE status = ?"
            params = (status.value if isinstance(status, JobStatus) else status,)
        query += " ORDER BY found_at DESC LIMIT ?"
        params += (limit,)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._load(r, Job) for r in rows]

    # ------------------------------------------------------------------
    # applications
    # ------------------------------------------------------------------
    def add_application(self, app: Application) -> Application:
        with self._connect() as conn:
            self._insert(
                conn,
                "applications",
                {"id": app.id, "job_id": app.job_id, "status": app.status, "created_at": app.created_at},
                app,
            )
        return app

    def update_application(self, app: Application) -> None:
        app.touch()
        with self._connect() as conn:
            self._replace(
                conn,
                "applications",
                {"id": app.id, "job_id": app.job_id, "status": app.status, "created_at": app.created_at},
                app,
            )

    def get_application(self, app_id: str) -> Application | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()
        return self._load(row, Application) if row else None

    def find_application_for_job(self, job_id: str) -> Application | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE job_id = ? ORDER BY created_at DESC LIMIT 1",
                (job_id,),
            ).fetchone()
        return self._load(row, Application) if row else None

    def list_applications(self, status: str | ApplicationStatus | None = None, limit: int = 200) -> list[Application]:
        query = "SELECT * FROM applications"
        params: tuple[Any, ...] = ()
        if status is not None:
            query += " WHERE status = ?"
            params = (status.value if isinstance(status, ApplicationStatus) else status,)
        query += " ORDER BY created_at DESC LIMIT ?"
        params += (limit,)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._load(r, Application) for r in rows]

    # ------------------------------------------------------------------
    # human tasks
    # ------------------------------------------------------------------
    def add_human_task(self, task: HumanTask) -> HumanTask:
        with self._connect() as conn:
            self._insert(
                conn,
                "human_tasks",
                {
                    "id": task.id,
                    "status": task.status,
                    "kind": task.kind,
                    "priority": task.priority,
                    "created_at": task.created_at,
                },
                task,
            )
        return task

    def update_human_task(self, task: HumanTask) -> None:
        task.touch()
        with self._connect() as conn:
            self._replace(
                conn,
                "human_tasks",
                {
                    "id": task.id,
                    "status": task.status,
                    "kind": task.kind,
                    "priority": task.priority,
                    "created_at": task.created_at,
                },
                task,
            )

    def get_human_task(self, task_id: str) -> HumanTask | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM human_tasks WHERE id = ?", (task_id,)).fetchone()
        return self._load(row, HumanTask) if row else None

    def list_human_tasks(
        self,
        status: str | HumanTaskStatus | None = HumanTaskStatus.OPEN,
        kind: str | None = None,
        limit: int = 200,
    ) -> list[HumanTask]:
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value if isinstance(status, HumanTaskStatus) else status)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        query = "SELECT * FROM human_tasks"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._load(r, HumanTask) for r in rows]

    def resolve_human_task(self, task_id: str, resolution: dict[str, Any] | None = None) -> HumanTask | None:
        task = self.get_human_task(task_id)
        if task is None:
            return None
        task.resolve(resolution)
        self.update_human_task(task)
        return task

    # ------------------------------------------------------------------
    # engagements
    # ------------------------------------------------------------------
    def add_engagement(self, eng: Engagement) -> Engagement:
        with self._connect() as conn:
            self._insert(
                conn,
                "engagements",
                {"id": eng.id, "status": eng.status, "company": eng.company, "created_at": eng.created_at},
                eng,
            )
        return eng

    def update_engagement(self, eng: Engagement) -> None:
        eng.touch()
        with self._connect() as conn:
            self._replace(
                conn,
                "engagements",
                {"id": eng.id, "status": eng.status, "company": eng.company, "created_at": eng.created_at},
                eng,
            )

    def get_engagement(self, eng_id: str) -> Engagement | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM engagements WHERE id = ?", (eng_id,)).fetchone()
        return self._load(row, Engagement) if row else None

    def list_engagements(self, status: str | None = None, limit: int = 200) -> list[Engagement]:
        query = "SELECT * FROM engagements"
        params: tuple[Any, ...] = ()
        if status is not None:
            query += " WHERE status = ?"
            params = (status,)
        query += " ORDER BY created_at DESC LIMIT ?"
        params += (limit,)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._load(r, Engagement) for r in rows]

    # ------------------------------------------------------------------
    # content plans
    # ------------------------------------------------------------------
    def save_content_plan(self, plan: ContentPlan) -> ContentPlan:
        with self._connect() as conn:
            self._insert(
                conn,
                "content_plans",
                {
                    "id": plan.id,
                    "engagement_id": plan.engagement_id,
                    "week_start": plan.week_start,
                    "status": plan.status,
                    "created_at": plan.created_at,
                },
                plan,
            )
        return plan

    def update_content_plan(self, plan: ContentPlan) -> None:
        plan.touch()
        with self._connect() as conn:
            self._replace(
                conn,
                "content_plans",
                {
                    "id": plan.id,
                    "engagement_id": plan.engagement_id,
                    "week_start": plan.week_start,
                    "status": plan.status,
                    "created_at": plan.created_at,
                },
                plan,
            )

    def get_content_plan(self, plan_id: str) -> ContentPlan | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM content_plans WHERE id = ?", (plan_id,)).fetchone()
        return self._load(row, ContentPlan) if row else None

    def latest_content_plan(self, engagement_id: str) -> ContentPlan | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM content_plans WHERE engagement_id = ? ORDER BY created_at DESC LIMIT 1",
                (engagement_id,),
            ).fetchone()
        return self._load(row, ContentPlan) if row else None

    def list_content_plans(self, engagement_id: str | None = None, limit: int = 100) -> list[ContentPlan]:
        query = "SELECT * FROM content_plans"
        params: tuple[Any, ...] = ()
        if engagement_id is not None:
            query += " WHERE engagement_id = ?"
            params = (engagement_id,)
        query += " ORDER BY created_at DESC LIMIT ?"
        params += (limit,)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._load(r, ContentPlan) for r in rows]

    # ------------------------------------------------------------------
    # email
    # ------------------------------------------------------------------
    def add_email(self, email: EmailMessage) -> EmailMessage | None:
        """Insert an email; returns ``None`` if the uid already exists."""
        with self._connect() as conn:
            if email.uid:
                existing = conn.execute(
                    "SELECT id FROM emails WHERE uid = ? AND folder = ?",
                    (email.uid, email.folder),
                ).fetchone()
                if existing:
                    return None
            self._insert(
                conn,
                "emails",
                {
                    "id": email.id,
                    "uid": email.uid,
                    "folder": email.folder,
                    "classification": email.classification,
                    "handled": int(email.handled),
                    "created_at": email.created_at,
                },
                email,
            )
        return email

    def update_email(self, email: EmailMessage) -> None:
        email.touch()
        with self._connect() as conn:
            self._replace(
                conn,
                "emails",
                {
                    "id": email.id,
                    "uid": email.uid,
                    "folder": email.folder,
                    "classification": email.classification,
                    "handled": int(email.handled),
                    "created_at": email.created_at,
                },
                email,
            )

    def get_email(self, email_id: str) -> EmailMessage | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
        return self._load(row, EmailMessage) if row else None

    def list_emails(self, handled: bool | None = None, limit: int = 200) -> list[EmailMessage]:
        query = "SELECT * FROM emails"
        params: tuple[Any, ...] = ()
        if handled is not None:
            query += " WHERE handled = ?"
            params = (int(handled),)
        query += " ORDER BY created_at DESC LIMIT ?"
        params += (limit,)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._load(r, EmailMessage) for r in rows]

    # ------------------------------------------------------------------
    # post logs
    # ------------------------------------------------------------------
    def add_post_log(self, log: PostLog) -> PostLog:
        with self._connect() as conn:
            self._insert(
                conn,
                "post_logs",
                {
                    "id": log.id,
                    "engagement_id": log.engagement_id,
                    "platform": log.platform,
                    "status": log.status,
                    "created_at": log.created_at,
                },
                log,
            )
        return log

    def list_post_logs(self, engagement_id: str | None = None, limit: int = 200) -> list[PostLog]:
        query = "SELECT * FROM post_logs"
        params: tuple[Any, ...] = ()
        if engagement_id is not None:
            query += " WHERE engagement_id = ?"
            params = (engagement_id,)
        query += " ORDER BY created_at DESC LIMIT ?"
        params += (limit,)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._load(r, PostLog) for r in rows]

    # ------------------------------------------------------------------
    # summaries
    # ------------------------------------------------------------------
    def counts(self) -> dict[str, int]:
        with self._connect() as conn:
            def one(sql: str, *args: Any) -> int:
                return int(conn.execute(sql, args).fetchone()[0])

            return {
                "jobs": one("SELECT COUNT(*) FROM jobs"),
                "jobs_new": one("SELECT COUNT(*) FROM jobs WHERE status = ?", JobStatus.NEW.value),
                "applications": one("SELECT COUNT(*) FROM applications"),
                "applications_submitted": one(
                    "SELECT COUNT(*) FROM applications WHERE status IN (?, ?, ?, ?)",
                    ApplicationStatus.SUBMITTED.value,
                    ApplicationStatus.ACKNOWLEDGED.value,
                    ApplicationStatus.INTERVIEW.value,
                    ApplicationStatus.OFFER.value,
                ),
                "human_tasks_open": one(
                    "SELECT COUNT(*) FROM human_tasks WHERE status = ?", HumanTaskStatus.OPEN.value
                ),
                "engagements_active": one("SELECT COUNT(*) FROM engagements WHERE status = ?", "active"),
                "emails": one("SELECT COUNT(*) FROM emails"),
            }
