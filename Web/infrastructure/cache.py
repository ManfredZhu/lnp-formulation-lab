# -*- coding: utf-8 -*-
"""进程内 TTL 缓存（只缓存不可变数据/计算结果，不缓存用户完整配方）。"""
from __future__ import annotations

import threading
import time


class TTLCache:
    def __init__(self, ttl_seconds: int = 3600):
        self.ttl = ttl_seconds
        self._data = {}
        self._lock = threading.RLock()

    def get(self, key):
        with self._lock:
            item = self._data.get(key)
            if not item:
                return None
            expires, value = item
            if expires < time.time():
                self._data.pop(key, None)
                return None
            return value

    def set(self, key, value, ttl: int | None = None):
        with self._lock:
            self._data[key] = (time.time() + (ttl or self.ttl), value)

    def clear(self):
        with self._lock:
            self._data.clear()