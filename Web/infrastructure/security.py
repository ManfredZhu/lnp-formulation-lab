# -*- coding: utf-8 -*-
"""内存限流、CSRF 与基础安全辅助。"""
from __future__ import annotations

import secrets
import threading
import time
from collections import deque


class RateLimiter:
    """单进程滑动窗口限流（M1 单实例；多实例需外置存储）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._hits: dict[str, deque] = {}
        self._last_cleanup = time.time()

    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
        now = time.time()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - window_seconds:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(window_seconds - (now - q[0])))
                return False, retry_after
            q.append(now)
            if now - self._last_cleanup > 300:
                stale = [k for k, dq in self._hits.items() if not dq or dq[-1] <= now - 300]
                for k in stale:
                    self._hits.pop(k, None)
                self._last_cleanup = now
            return True, 0

    def reset(self):
        with self._lock:
            self._hits.clear()


def ensure_csrf_token(session) -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(24)
        session["csrf_token"] = token
    return token


def verify_csrf(session, provided: str | None) -> bool:
    expected = session.get("csrf_token")
    if not expected or not provided:
        return False
    return secrets.compare_digest(str(expected), str(provided))


def client_key(request) -> str:
    # 不信任客户端 IP 头；ModelScope/反向代理下依赖 remote_addr
    return request.remote_addr or "unknown"