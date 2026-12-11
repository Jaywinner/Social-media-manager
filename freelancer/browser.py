"""Real browser sessions: human login capture + live composer hand-off.

The human logs in themselves inside a real Chromium window (shown in the UI via
noVNC, or on their own desktop).  We never see passwords.  When the login is
detected we save a Playwright ``storage_state`` and reuse it to publish.

This module is deliberately dependency-light: Playwright is imported lazily so
the rest of the app (and the test suite) works without a browser installed.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Settings
from .models import SocialAccount, utcnow

LAUNCH_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--disable-blink-features=AutomationControlled",
    "--window-size=1400,860",
    "--start-maximized",
]


@dataclass
class LoginSession:
    id: str
    platform: str
    engagement_id: str = ""
    mode: str = "login"  # login | composer
    state: str = "starting"  # starting|waiting|connected|composing|failed|timeout|closed
    message: str = ""
    current_url: str = ""
    started_at: str = field(default_factory=utcnow)
    finished_at: str = ""
    storage_state_path: str = ""
    handle: str = ""
    _frame: bytes | None = None
    _stop: threading.Event = field(default_factory=threading.Event)
    _force: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def set_frame(self, data: bytes | None) -> None:
        with self._lock:
            self._frame = data

    def frame(self) -> bytes | None:
        with self._lock:
            return self._frame

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "platform": self.platform,
            "engagement_id": self.engagement_id,
            "mode": self.mode,
            "state": self.state,
            "message": self.message,
            "current_url": self.current_url,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "storage_state_path": self.storage_state_path,
            "handle": self.handle,
            "has_frame": self.frame() is not None,
        }


class BrowserManager:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._sessions: dict[str, LoginSession] = {}
        self._active: LoginSession | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def platforms(self) -> dict[str, dict[str, Any]]:
        return self.settings.social_platforms

    def start_login(self, platform: str, engagement_id: str = "") -> LoginSession:
        if platform not in self.settings.social_platforms:
            raise ValueError(f"Unknown platform: {platform}")
        with self._lock:
            if self._active is not None and self._active.state in {"starting", "waiting", "composing"}:
                raise RuntimeError("A live browser session is already open. Finish it first.")
            session = LoginSession(id=uuid.uuid4().hex[:10], platform=platform,
                                   engagement_id=engagement_id, mode="login")
            self._sessions[session.id] = session
            self._active = session
        threading.Thread(target=self._login_worker, args=(session,), daemon=True).start()
        return session

    def start_composer(
        self,
        platform: str,
        account: SocialAccount,
        *,
        engagement_id: str = "",
        caption: str = "",
        image_path: str = "",
        composer_url: str = "",
    ) -> LoginSession:
        if platform not in self.settings.social_platforms:
            raise ValueError(f"Unknown platform: {platform}")
        with self._lock:
            if self._active is not None and self._active.state in {"starting", "waiting", "composing"}:
                raise RuntimeError("A live browser session is already open. Finish it first.")
            session = LoginSession(id=uuid.uuid4().hex[:10], platform=platform,
                                   engagement_id=engagement_id, mode="composer")
            self._sessions[session.id] = session
            self._active = session
        threading.Thread(
            target=self._composer_worker,
            args=(session, account, caption, image_path, composer_url),
            daemon=True,
        ).start()
        return session

    def get(self, session_id: str) -> LoginSession | None:
        return self._sessions.get(session_id)

    def frame(self, session_id: str) -> bytes | None:
        session = self._sessions.get(session_id)
        return session.frame() if session else None

    def capture(self, session_id: str) -> bool:
        session = self._sessions.get(session_id)
        if not session:
            return False
        session._force.set()
        return True

    def close(self, session_id: str) -> bool:
        session = self._sessions.get(session_id)
        if not session:
            return False
        session._stop.set()
        return True

    def list_sessions(self) -> list[dict[str, Any]]:
        return [s.snapshot() for s in self._sessions.values()]

    def disconnect(self, account: SocialAccount) -> None:
        path = Path(account.storage_state_path) if account.storage_state_path else None
        if path and path.exists():
            try:
                path.unlink()
            except OSError:
                pass
        account.connected = False
        account.storage_state_path = ""
        account.status = "disconnected"

    def test_account(self, account: SocialAccount) -> dict[str, Any]:
        """Open the platform with the saved session and report whether it's valid."""
        state = Path(account.storage_state_path) if account.storage_state_path else None
        if not state or not state.exists():
            return {"ok": False, "error": "No saved session. Connect the account first."}
        cfg = self.settings.social_platforms.get(account.platform, {})
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = self._launch(p, headless=True)
                context = browser.new_context(storage_state=str(state), viewport={"width": 1280, "height": 860})
                page = context.new_page()
                page.goto(cfg.get("home_url") or cfg.get("login_url"), wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2500)
                logged_in = self._is_logged_in(context, page, cfg)
                handle = self._detect_handle(page, account.platform)
                screenshot = ""
                try:
                    shot = self.settings.generated_dir / f"check-{account.platform}-{uuid.uuid4().hex[:6]}.png"
                    page.screenshot(path=str(shot))
                    screenshot = str(shot)
                except Exception:
                    pass
                browser.close()
            account.last_checked = utcnow()
            account.status = "session valid" if logged_in else "session expired"
            account.connected = logged_in
            return {"ok": logged_in, "status": account.status, "handle": handle, "screenshot": screenshot}
        except Exception as exc:
            return {"ok": False, "error": str(exc)[:400]}

    # ------------------------------------------------------------------
    # workers
    # ------------------------------------------------------------------
    def _login_worker(self, session: LoginSession) -> None:
        cfg = self.settings.social_platforms[session.platform]
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = self._launch(p)
                context = browser.new_context(viewport={"width": 1400, "height": 860}, locale="en-US")
                page = context.new_page()
                page.goto(cfg.get("login_url") or cfg.get("home_url"), wait_until="domcontentloaded", timeout=60000)
                session.state = "waiting"
                session.message = "Log in in the live browser, then this closes automatically."
                deadline = time.time() + self.settings.login_timeout_seconds
                connected = False
                while not session._stop.is_set() and time.time() < deadline:
                    try:
                        session.current_url = page.url
                        session.set_frame(page.screenshot(type="jpeg", quality=55))
                    except Exception:
                        pass
                    if session._force.is_set() or self._is_logged_in(context, page, cfg):
                        state = context.storage_state()
                        path = self._save_state(session.platform, state)
                        session.storage_state_path = str(path)
                        session.handle = self._detect_handle(page, session.platform)
                        session.state = "connected"
                        session.message = "Session captured. You're connected."
                        session.finished_at = utcnow()
                        try:
                            session.set_frame(page.screenshot(type="jpeg", quality=55))
                        except Exception:
                            pass
                        connected = True
                        time.sleep(2)
                        break
                    time.sleep(1.2)
                if not connected and session.state != "connected":
                    if session._stop.is_set():
                        session.state = "closed"
                        session.message = "Login cancelled."
                    else:
                        session.state = "timeout"
                        session.message = "Login timed out. Try again."
                    session.finished_at = utcnow()
                try:
                    browser.close()
                except Exception:
                    pass
        except Exception as exc:  # pragma: no cover - depends on browser
            session.state = "failed"
            session.message = str(exc)[:400]
            session.finished_at = utcnow()
        finally:
            with self._lock:
                if self._active is session:
                    self._active = None

    def _composer_worker(
        self,
        session: LoginSession,
        account: SocialAccount,
        caption: str,
        image_path: str,
        composer_url: str,
    ) -> None:
        cfg = self.settings.social_platforms[session.platform]
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = self._launch(p)
                context = browser.new_context(
                    storage_state=account.storage_state_path or None,
                    viewport={"width": 1400, "height": 860}, locale="en-US",
                )
                page = context.new_page()
                page.goto(composer_url or cfg.get("home_url"), wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2000)
                self._prefill(page, session.platform, caption, image_path)
                session.state = "composing"
                session.message = "Content is pre-filled. Review it and click Post yourself, then press Done."
                deadline = time.time() + self.settings.login_timeout_seconds
                while not session._stop.is_set() and time.time() < deadline:
                    try:
                        session.current_url = page.url
                        session.set_frame(page.screenshot(type="jpeg", quality=55))
                    except Exception:
                        pass
                    time.sleep(1.5)
                if session.state == "composing":
                    session.state = "closed"
                    session.message = "Composer closed."
                    session.finished_at = utcnow()
                try:
                    browser.close()
                except Exception:
                    pass
        except Exception as exc:  # pragma: no cover
            session.state = "failed"
            session.message = str(exc)[:400]
            session.finished_at = utcnow()
        finally:
            with self._lock:
                if self._active is session:
                    self._active = None

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _launch(self, p, headless: bool | None = None):
        kwargs: dict[str, Any] = {
            "headless": self.settings.browser_headless if headless is None else headless,
            "args": LAUNCH_ARGS,
        }
        if self.settings.browser_executable:
            kwargs["executable_path"] = self.settings.browser_executable
        return p.chromium.launch(**kwargs)

    def _save_state(self, platform: str, state: dict[str, Any]) -> Path:
        self.settings.ensure_dirs()
        path = self.settings.storage_states_dir / f"{platform}.json"
        path.write_text(json.dumps(state))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return path

    def _is_logged_in(self, context, page, cfg: dict[str, Any]) -> bool:
        try:
            names = {c.get("name") for c in context.cookies()}
        except Exception:
            names = set()
        if set(cfg.get("cookies") or []) & names:
            return True
        home = (cfg.get("home_url") or "").rstrip("/")
        url = (page.url or "").rstrip("/")
        if home and url.startswith(home):
            return True
        login = (cfg.get("login_url") or "").rstrip("/")
        if login and url.startswith(login) and "login" not in url.lower():
            return True
        return False

    def _detect_handle(self, page, platform: str) -> str:
        try:
            if platform == "x":
                el = page.query_selector("[data-testid='UserName']")
                return (el.inner_text().strip() if el else "")[:60]
            if platform == "linkedin":
                el = page.query_selector(".global-nav__me-photo, img.global-nav__me-photo")
                return (el.get_attribute("alt") or "")[:60] if el else ""
        except Exception:
            pass
        return ""

    def _prefill(self, page, platform: str, caption: str, image_path: str) -> None:
        """Best-effort prefill of a platform composer; never clicks Publish."""
        try:
            if platform == "linkedin":
                page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=45000)
                btn = self._first(page, ["button:has-text('Start a post')", "text=Start a post"])
                if btn:
                    btn.click()
                    page.wait_for_timeout(1500)
                    editor = page.query_selector("div[role='dialog'] div[contenteditable='true']")
                    if editor:
                        editor.click()
                        page.keyboard.type(caption[:2900])
            elif platform == "x":
                page.goto("https://x.com/compose/post", wait_until="domcontentloaded", timeout=45000)
                editor = page.wait_for_selector("div[data-testid='tweetTextarea_0']", timeout=20000)
                editor.click()
                page.keyboard.type(caption[:280])
            elif platform in {"facebook", "meta_business"}:
                page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=45000)
                btn = self._first(page, ["div[role='button']:has-text(\"What's on your mind\")", "text=What's on your mind?"])
                if btn:
                    btn.click()
                    page.wait_for_timeout(1500)
                    editor = page.query_selector("div[role='dialog'] div[contenteditable='true']")
                    if editor:
                        editor.click()
                        page.keyboard.type(caption[:5000])
            elif platform == "instagram":
                page.goto("https://business.facebook.com/latest/composer", wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2500)
                editor = page.query_selector("div[contenteditable='true']")
                if editor:
                    editor.click()
                    page.keyboard.type(caption[:2200])
            elif platform == "pinterest":
                page.goto("https://www.pinterest.com/pin-builder/", wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2000)
                if image_path and Path(image_path).exists():
                    inp = page.query_selector("input[type='file']")
                    if inp:
                        inp.set_input_files(image_path)
            elif platform == "tiktok":
                page.goto("https://www.tiktok.com/tiktokstudio/upload", wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2000)
                if image_path and Path(image_path).exists():
                    inp = page.query_selector("input[type='file']")
                    if inp:
                        inp.set_input_files(image_path)
        except Exception:
            pass

    @staticmethod
    def _first(page, selectors: list[str]):
        for selector in selectors:
            try:
                el = page.query_selector(selector)
                if el:
                    return el
            except Exception:
                continue
        return None


_MANAGERS: dict[str, BrowserManager] = {}


def get_browser_manager(settings: Settings) -> BrowserManager:
    """One manager per data dir (process-wide) so sessions survive requests."""
    key = str(settings.data_dir)
    if key not in _MANAGERS:
        _MANAGERS[key] = BrowserManager(settings)
    return _MANAGERS[key]
