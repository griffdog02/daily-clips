"""Signed-in Microsoft Edge (Playwright, persistent profile) for publishers that need a login
or refuse plain HTTP.

Security model
  * The app never sees or stores publisher passwords. PR signs in interactively, once, in a real
    Edge window (`python -m app.jobs.publisher_signin` or the Sources page button).
  * Edge keeps its own session cookies in the dedicated profile folder (app.browser_profile_dir),
    which lives under the app's runtime directory and is protected by the Windows account.
  * The profile is separate from anyone's personal Edge profile and is git-ignored.
  * MFA/CAPTCHA are always completed by a person; nothing here automates them.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from app.models import utcnow
from app.settings import Config

log = logging.getLogger(__name__)
MARKER = "dailyclips-signin.json"


def playwright_installed() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False
    return True


def profile_ready(cfg: Config) -> bool:
    return (cfg.browser_profile_dir / MARKER).exists()


def signin_info(cfg: Config) -> dict | None:
    p = cfg.browser_profile_dir / MARKER
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


def browser_available(cfg: Config) -> bool:
    return cfg.collection.browser_fallback and playwright_installed() and profile_ready(cfg)


@dataclass
class BrowserPage:
    url: str
    html: str = ""
    status: int | None = None
    final_url: str | None = None
    error: str | None = None
    content: bytes = b""  # raw response body (fetch_raw)


class BrowserFetcher:
    """Use from ONE thread only (Playwright's sync API is not thread-safe). Open lazily, close after."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._pw = None
        self._ctx = None

    def __enter__(self) -> BrowserFetcher:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _open(self) -> None:
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        self._ctx = self._pw.chromium.launch_persistent_context(
            str(self.cfg.browser_profile_dir),
            channel="msedge",
            headless=self.cfg.collection.browser_headless,
        )

    def fetch(self, url: str) -> BrowserPage:
        try:
            if self._ctx is None:
                self._open()
            page = self._ctx.new_page()
            try:
                resp = page.goto(url, wait_until="domcontentloaded",
                                 timeout=self.cfg.collection.browser_timeout_seconds * 1000)
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:  # noqa: BLE001 - busy pages never go idle; content is usually there
                    pass
                return BrowserPage(url, html=page.content(), status=resp.status if resp else None,
                                   final_url=page.url)
            finally:
                page.close()
        except Exception as exc:  # noqa: BLE001
            log.warning("browser_fetch_failed url=%s error=%s", url, type(exc).__name__)
            return BrowserPage(url, error=f"Browser retrieval failed: {type(exc).__name__}")

    def fetch_raw(self, url: str) -> BrowserPage:
        """Raw bytes (e.g. an RSS feed) through the signed-in session's cookies, without rendering."""
        try:
            if self._ctx is None:
                self._open()
            resp = self._ctx.request.get(url, timeout=self.cfg.collection.browser_timeout_seconds * 1000)
            if resp.status >= 400:
                return BrowserPage(url, status=resp.status, error=f"HTTP {resp.status}")
            body = resp.body()
            return BrowserPage(url, html=body.decode("utf-8", errors="replace"), content=body,
                               status=resp.status, final_url=resp.url)
        except Exception as exc:  # noqa: BLE001
            log.warning("browser_fetch_raw_failed url=%s error=%s", url, type(exc).__name__)
            return BrowserPage(url, error=f"Browser retrieval failed: {type(exc).__name__}")

    def close(self) -> None:
        if self._ctx is not None:
            self._ctx.close()
        if self._pw is not None:
            self._pw.stop()
        self._ctx = self._pw = None


def open_signin_window(cfg: Config, urls: list[str]) -> None:
    """Open a visible Edge window on the dedicated profile with one tab per publisher.
    Blocks until the person closes the window, then records (non-secret) sign-in metadata."""
    from playwright.sync_api import sync_playwright

    profile: Path = cfg.browser_profile_dir
    profile.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(profile), channel="msedge", headless=False,
                                                    no_viewport=True)
        first = ctx.pages[0] if ctx.pages else ctx.new_page()
        for i, url in enumerate(urls):
            page = first if i == 0 else ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
            except Exception:  # noqa: BLE001 - the person can navigate manually
                pass
        ctx.wait_for_event("close", timeout=0)
    (profile / MARKER).write_text(
        json.dumps({"signed_in_at": utcnow().isoformat() + "Z", "sites": urls}, indent=2), encoding="utf-8"
    )
