"""Polite HTTP fetching: honest User-Agent, robots.txt, timeouts, per-host spacing, and
classification of block/paywall responses so failures are explained, never silent."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.settings import CollectionSection

log = logging.getLogger(__name__)

BLOCK_CODES = {401: "requires sign-in", 402: "paywall/payment required", 403: "access denied to automated requests",
               429: "rate limited"}
JS_WALL_MARKERS = ("please enable js", "enable javascript", "are you a robot", "verify you are human",
                   "captcha", "access denied")


@dataclass
class FetchResult:
    url: str
    status: int | None = None
    text: str = ""
    content: bytes = b""
    final_url: str | None = None
    error: str | None = None
    blocked: bool = False  # publisher refused us; a signed-in browser may succeed

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and 200 <= self.status < 300


class Fetcher:
    def __init__(self, cfg: CollectionSection, client: httpx.Client | None = None, min_interval: float = 0.5):
        self.cfg = cfg
        self.client = client or httpx.Client(
            headers={
                "User-Agent": cfg.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/rss+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.8",
            },
            follow_redirects=True,
            timeout=cfg.request_timeout_seconds,
        )
        self.min_interval = min_interval
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last_hit: dict[str, float] = {}
        self._lock = threading.Lock()
        self._host_locks: dict[str, threading.Lock] = {}

    def close(self) -> None:
        self.client.close()

    # -------------------------------------------------------------- robots
    def _robots_for(self, url: str) -> RobotFileParser | None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        with self._lock:
            if origin in self._robots:
                return self._robots[origin]
        parser: RobotFileParser | None = None
        try:
            r = self.client.get(origin + "/robots.txt", timeout=10)
            if r.status_code == 200:
                parser = RobotFileParser()
                parser.parse(r.text.splitlines())
        except httpx.HTTPError:
            parser = None  # unreachable robots.txt: treat as no restrictions (standard behaviour)
        with self._lock:
            self._robots[origin] = parser
        return parser

    def allowed(self, url: str) -> bool:
        if not self.cfg.respect_robots_txt:
            return True
        parser = self._robots_for(url)
        if parser is None:
            return True
        return parser.can_fetch("DailyClips", url) or False

    # -------------------------------------------------------------- fetch
    def _space(self, host: str) -> None:
        with self._lock:
            lock = self._host_locks.setdefault(host, threading.Lock())
        with lock:
            wait = self._last_hit.get(host, 0) + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last_hit[host] = time.monotonic()

    def get(self, url: str) -> FetchResult:
        if not self.allowed(url):
            return FetchResult(url, error="Disallowed by the publisher's robots.txt", blocked=False)
        self._space(urlsplit(url).netloc)
        try:
            r = self.client.get(url)
        except httpx.TimeoutException:
            return FetchResult(url, error="Timed out")
        except httpx.HTTPError as exc:
            return FetchResult(url, error=f"Network error: {type(exc).__name__}")
        res = FetchResult(url, status=r.status_code, text=r.text, content=r.content, final_url=str(r.url))
        if r.status_code in BLOCK_CODES:
            res.error = f"HTTP {r.status_code}: {BLOCK_CODES[r.status_code]}"
            res.blocked = True
        elif r.status_code >= 400:
            res.error = f"HTTP {r.status_code}"
        elif len(r.text) < 20000 and any(m in r.text.lower() for m in JS_WALL_MARKERS):
            res.error = "Publisher returned a JavaScript/anti-bot wall"
            res.blocked = True
        return res
