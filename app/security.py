"""Small security helpers: rate limiting, client IP, nickname cleaning, security headers."""
from __future__ import annotations

import os
import re
import threading
import time
import unicodedata
from collections import deque
from typing import Optional

from fastapi import Request

# Render appends the real client IP to the END of X-Forwarded-For and does not remove values a client sent,
# so the right-most entry is the trustworthy one. Behind more proxies, raise TRUSTED_PROXY_HOPS.
PROXY_HOPS = int(os.getenv("TRUSTED_PROXY_HOPS", "1"))


def client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "")
    parts = [p.strip() for p in xff.split(",") if p.strip()]
    if PROXY_HOPS > 0 and len(parts) >= PROXY_HOPS:
        return parts[-PROXY_HOPS]
    return request.client.host if request.client else "unknown"


class RateLimiter:
    """Sliding-window limits kept in memory. IP addresses are never written to disk."""

    def __init__(self):
        self.hits: dict[tuple[str, str], deque] = {}
        self.lock = threading.Lock()
        self.last_sweep = time.time()

    def allow(self, key: str, bucket: str, limit: int, window: float) -> bool:
        now = time.time()
        with self.lock:
            q = self.hits.setdefault((bucket, key), deque())
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if now - self.last_sweep > 300:                      # forget idle visitors
                self.hits = {k: v for k, v in self.hits.items() if v and v[-1] > now - 900}
                self.last_sweep = now
            return True


# Limits are per IP address. A whole classroom on university Wi-Fi can share ONE public IP,
# so they are generous: they stop scripts and floods, not a class of 60.
LIMITS = {                      # bucket: (requests, seconds)
    "api": (3000, 60),          # everything under /api (60 students behind one IP need ~500/min)
    "run": (120, 60),           # per ranked run, not per IP: a real player needs about 20/min
    "new_run": (90, 600),       # starting ranked runs
    "new_league": (10, 3600),   # creating leagues
    "new_room": (15, 600),      # creating live-quiz rooms
}

_SPACE = re.compile(r"\s+")
_ALLOWED = re.compile(r"[^\w .\-'!?]", re.UNICODE)


def clean_nickname(raw: str, max_len: int = 24, min_len: int = 2) -> Optional[str]:
    s = unicodedata.normalize("NFKC", raw or "")
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] != "C")   # drop control/invisible characters
    s = _ALLOWED.sub("", s)
    s = _SPACE.sub(" ", s).strip()[:max_len].strip()
    return s if len(s) >= min_len else None


CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "img-src 'self' data:; connect-src 'self'; font-src 'self' https://fonts.gstatic.com; object-src 'none'; base-uri 'self'; "
       "form-action 'self'; frame-ancestors 'none'")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": CSP,
}
HSTS = "max-age=31536000; includeSubDomains"
