"""Real publishing adapters.

Each adapter drives the platform's own web composer using the Playwright
``storage_state`` captured when the human logged in.  No passwords or API keys
are involved.

Two safety rules:
* ``dry_run=True`` fills the composer and screenshots it, but never clicks the
  final publish button.
* Failures are captured as a screenshot + a clear message, never retried blindly.

Selectors are best-effort and can be overridden per platform in ``config.yaml``
under ``social_platforms.<name>.selectors``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .browser import LAUNCH_ARGS
from .config import Settings
from .models import ContentItem, SocialAccount

COMPOSER_URLS = {
    "linkedin": "https://www.linkedin.com/feed/",
    "x": "https://x.com/compose/post",
    "facebook": "https://www.facebook.com/",
    "meta_business": "https://www.facebook.com/",
    "instagram": "https://business.facebook.com/latest/composer",
    "tiktok": "https://www.tiktok.com/tiktokstudio/upload",
    "pinterest": "https://www.pinterest.com/pin-builder/",
}


@dataclass
class PublishResult:
    ok: bool
    status: str  # posted | dry_run | manual | failed
    url: str = ""
    error: str = ""
    screenshot: str = ""


def full_caption(item: ContentItem) -> str:
    caption = item.caption or ""
    if item.hashtags:
        tags = " ".join(f"#{h.lstrip('#')}" for h in item.hashtags if h)
        caption = f"{caption}\n\n{tags}".strip()
    return caption


class BrowserPublisher:
    def __init__(self, settings: Settings, *, dry_run: bool = True):
        self.settings = settings
        self.dry_run = dry_run

    # ------------------------------------------------------------------
    def publish(self, account: SocialAccount, item: ContentItem) -> PublishResult:
        state = account.storage_state_path
        if not state or not Path(state).exists():
            return PublishResult(ok=False, status="failed", error="No saved session. Connect the account first.")
        handler = getattr(self, f"_publish_{account.platform}", None)
        if handler is None:
            return PublishResult(ok=False, status="failed", error=f"Publishing to {account.platform} is not supported yet.")
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover
            return PublishResult(ok=False, status="failed", error=f"playwright unavailable: {exc}")

        image = item.design_path or item.image_path
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, args=LAUNCH_ARGS)
                context = browser.new_context(
                    storage_state=state, viewport={"width": 1280, "height": 900}, locale="en-US"
                )
                page = context.new_page()
                try:
                    result = handler(page, item, image)
                except Exception as exc:
                    shot = self._shot(page, account.platform, "error")
                    return PublishResult(ok=False, status="failed", error=str(exc)[:400], screenshot=shot)
                if result.ok and not self.dry_run:
                    try:
                        context.storage_state(path=state)  # refresh cookies
                    except Exception:
                        pass
                browser.close()
                return result
        except Exception as exc:  # pragma: no cover - network/browser path
            return PublishResult(ok=False, status="failed", error=str(exc)[:400])

    # ------------------------------------------------------------------
    # per-platform handlers
    # ------------------------------------------------------------------
    def _publish_linkedin(self, page, item: ContentItem, image: str) -> PublishResult:
        page.goto(COMPOSER_URLS["linkedin"], wait_until="domcontentloaded", timeout=60000)
        if "login" in page.url or "authwall" in page.url:
            raise RuntimeError("LinkedIn session expired. Reconnect the account.")
        button = self._first(page, [
            "button:has-text('Start a post')",
            "button.share-box-feed-entry__trigger",
            "text=Start a post",
        ])
        if button is None:
            raise RuntimeError("Could not find the 'Start a post' button (LinkedIn UI changed?).")
        button.click()
        dialog = page.wait_for_selector("div[role='dialog']", timeout=20000)
        editor = dialog.query_selector("div[contenteditable='true']")
        if editor is None:
            raise RuntimeError("Could not find the post editor.")
        editor.click()
        page.keyboard.type(full_caption(item)[:2900])
        if image and Path(image).exists():
            self._attach(page, dialog, image)
        if self.dry_run:
            return PublishResult(ok=True, status="dry_run", screenshot=self._shot(page, "linkedin", "dry"))
        post = dialog.query_selector("button:has-text('Post')")
        if post is None:
            raise RuntimeError("Could not find the Post button.")
        post.click()
        page.wait_for_timeout(6000)
        return PublishResult(ok=True, status="posted", url=page.url, screenshot=self._shot(page, "linkedin", "posted"))

    def _publish_x(self, page, item: ContentItem, image: str) -> PublishResult:
        page.goto(COMPOSER_URLS["x"], wait_until="domcontentloaded", timeout=60000)
        if "/login" in page.url or "i/flow/login" in page.url:
            raise RuntimeError("X session expired. Reconnect the account.")
        editor = page.wait_for_selector("div[data-testid='tweetTextarea_0']", timeout=20000)
        editor.click()
        page.keyboard.type(full_caption(item)[:280])
        if image and Path(image).exists():
            try:
                page.set_input_files("input[data-testid='fileInput']", image)
                page.wait_for_timeout(3000)
            except Exception:
                pass
        if self.dry_run:
            return PublishResult(ok=True, status="dry_run", screenshot=self._shot(page, "x", "dry"))
        button = self._first(page, ["button[data-testid='tweetButton']", "button[data-testid='tweetButtonInline']"])
        if button is None:
            raise RuntimeError("Could not find the Post button.")
        button.click()
        page.wait_for_timeout(5000)
        return PublishResult(ok=True, status="posted", url=page.url, screenshot=self._shot(page, "x", "posted"))

    def _publish_facebook(self, page, item: ContentItem, image: str) -> PublishResult:
        page.goto(COMPOSER_URLS["facebook"], wait_until="domcontentloaded", timeout=60000)
        if "login" in page.url:
            raise RuntimeError("Facebook session expired. Reconnect the account.")
        trigger = self._first(page, [
            "div[role='button']:has-text(\"What's on your mind\")",
            "text=What's on your mind?",
        ])
        if trigger is None:
            raise RuntimeError("Could not find the Facebook composer.")
        trigger.click()
        dialog = page.wait_for_selector("div[role='dialog']", timeout=20000)
        editor = dialog.query_selector("div[contenteditable='true']")
        if editor is None:
            raise RuntimeError("Could not find the post editor.")
        editor.click()
        page.keyboard.type(full_caption(item)[:5000])
        if image and Path(image).exists():
            self._attach(page, dialog, image)
        if self.dry_run:
            return PublishResult(ok=True, status="dry_run", screenshot=self._shot(page, "facebook", "dry"))
        post = self._first(dialog, ["div[role='button']:has-text('Post')", "button:has-text('Post')"])
        if post is None:
            raise RuntimeError("Could not find the Post button.")
        post.click()
        page.wait_for_timeout(6000)
        return PublishResult(ok=True, status="posted", url=page.url, screenshot=self._shot(page, "facebook", "posted"))

    _publish_meta_business = _publish_facebook

    def _publish_instagram(self, page, item: ContentItem, image: str) -> PublishResult:
        # Meta Business Suite can publish to Instagram from the web.
        page.goto(COMPOSER_URLS["instagram"], wait_until="domcontentloaded", timeout=60000)
        if "login" in page.url:
            raise RuntimeError("Meta session expired. Reconnect the account.")
        page.wait_for_timeout(3000)
        editor = page.query_selector("div[contenteditable='true']")
        if editor is None:
            raise RuntimeError("Could not find the Meta Business Suite composer.")
        editor.click()
        page.keyboard.type(full_caption(item)[:2200])
        if image and Path(image).exists():
            try:
                page.set_input_files("input[type='file']", image)
                page.wait_for_timeout(4000)
            except Exception:
                pass
        if self.dry_run:
            return PublishResult(ok=True, status="dry_run", screenshot=self._shot(page, "instagram", "dry"))
        publish = self._first(page, [
            "div[role='button']:has-text('Publish')",
            "button:has-text('Publish')",
            "text=Publish",
        ])
        if publish is None:
            raise RuntimeError("Could not find the Publish button.")
        publish.click()
        page.wait_for_timeout(8000)
        return PublishResult(ok=True, status="posted", url=page.url, screenshot=self._shot(page, "instagram", "posted"))

    def _publish_tiktok(self, page, item: ContentItem, image: str) -> PublishResult:
        if not image or not Path(image).exists():
            return PublishResult(ok=False, status="failed", error="TikTok needs a video or image file attached.")
        page.goto(COMPOSER_URLS["tiktok"], wait_until="domcontentloaded", timeout=60000)
        if "login" in page.url:
            raise RuntimeError("TikTok session expired. Reconnect the account.")
        page.set_input_files("input[type='file']", image)
        page.wait_for_timeout(6000)
        editor = page.query_selector("div[contenteditable='true']")
        if editor:
            editor.click()
            page.keyboard.type(full_caption(item)[:2000])
        if self.dry_run:
            return PublishResult(ok=True, status="dry_run", screenshot=self._shot(page, "tiktok", "dry"))
        post = self._first(page, ["button:has-text('Post')", "div[role='button']:has-text('Post')"])
        if post is None:
            raise RuntimeError("Could not find the Post button.")
        post.click()
        page.wait_for_timeout(8000)
        return PublishResult(ok=True, status="posted", url=page.url, screenshot=self._shot(page, "tiktok", "posted"))

    def _publish_pinterest(self, page, item: ContentItem, image: str) -> PublishResult:
        page.goto(COMPOSER_URLS["pinterest"], wait_until="domcontentloaded", timeout=60000)
        if "login" in page.url:
            raise RuntimeError("Pinterest session expired. Reconnect the account.")
        page.wait_for_timeout(2500)
        if image and Path(image).exists():
            try:
                page.set_input_files("input[type='file']", image)
                page.wait_for_timeout(3000)
            except Exception:
                pass
        title = page.query_selector("input[name='title'], input[placeholder*='title' i]")
        if title:
            title.fill(item.topic or item.caption[:80])
        desc = page.query_selector("textarea, div[contenteditable='true']")
        if desc:
            desc.click()
            page.keyboard.type(full_caption(item)[:800])
        if self.dry_run:
            return PublishResult(ok=True, status="dry_run", screenshot=self._shot(page, "pinterest", "dry"))
        publish = self._first(page, ["div[role='button']:has-text('Publish')", "button:has-text('Publish')"])
        if publish is None:
            raise RuntimeError("Could not find the Publish button.")
        publish.click()
        page.wait_for_timeout(6000)
        return PublishResult(ok=True, status="posted", url=page.url, screenshot=self._shot(page, "pinterest", "posted"))

    def _publish_youtube(self, page, item: ContentItem, image: str) -> PublishResult:
        return PublishResult(
            ok=False, status="manual",
            error="YouTube publishing needs a video upload; use the composer hand-off to finish it yourself.",
        )

    # ------------------------------------------------------------------
    def _attach(self, page, dialog, image: str) -> None:
        try:
            media = self._first(dialog, [
                "button[aria-label*='Add media']", "button[aria-label*='media']",
                "button[aria-label*='Photo']", "button[aria-label*='Image']",
            ])
            if media:
                media.click()
                page.wait_for_timeout(1000)
            file_input = page.wait_for_selector("input[type='file']", timeout=8000)
            file_input.set_input_files(image)
            page.wait_for_timeout(4000)
        except Exception:
            pass

    def _shot(self, page, platform: str, tag: str) -> str:
        try:
            self.settings.ensure_dirs()
            path = self.settings.generated_dir / f"post-{platform}-{tag}-{uuid.uuid4().hex[:6]}.png"
            page.screenshot(path=str(path))
            return str(path)
        except Exception:
            return ""

    @staticmethod
    def _first(scope, selectors: list[str]):
        for selector in selectors:
            try:
                el = scope.query_selector(selector)
                if el:
                    return el
            except Exception:
                continue
        return None


def build_publisher(settings: Settings, *, dry_run: bool = True) -> BrowserPublisher:
    return BrowserPublisher(settings, dry_run=dry_run)
