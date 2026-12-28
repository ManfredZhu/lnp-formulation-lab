# -*- coding: utf-8 -*-
"""有界任务执行器（无服务器持久队列；M1 同步请求内执行）。"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout


class TaskBusyError(RuntimeError):
    pass


class TaskTimeoutError(RuntimeError):
    pass


class TaskProvider:
    def __init__(self, max_workers: int = 2, timeout_seconds: float = 30):
        self.max_workers = max(1, int(max_workers))
        self.timeout_seconds = float(timeout_seconds)
        self._semaphore = threading.BoundedSemaphore(self.max_workers)
        self._executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="lnp-web-task")
        self._lock = threading.Lock()
        self._active = 0
        self._total = 0

    def run(self, fn, *args, timeout: float | None = None, **kwargs):
        if not self._semaphore.acquire(blocking=False):
            raise TaskBusyError("当前计算任务已满，请稍后重试")
        with self._lock:
            self._active += 1
            self._total += 1
        fut = self._executor.submit(fn, *args, **kwargs)
        try:
            return fut.result(timeout=timeout or self.timeout_seconds)
        except FutureTimeout as e:
            fut.cancel()
            raise TaskTimeoutError("计算超时，已终止等待；请缩小输入规模后重试") from e
        finally:
            with self._lock:
                self._active -= 1
            self._semaphore.release()

    def stats(self) -> dict:
        with self._lock:
            return {"active": self._active, "total": self._total, "max_workers": self.max_workers}

    def shutdown(self):
        self._executor.shutdown(wait=False, cancel_futures=True)