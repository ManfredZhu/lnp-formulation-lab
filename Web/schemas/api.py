# -*- coding: utf-8 -*-
"""API 响应封装与请求 ID。"""
from __future__ import annotations

import uuid
from typing import Any


def ok(data: Any, meta: dict | None = None, warnings: list | None = None) -> dict:
    return {
        "data": data,
        "meta": meta or {},
        "warnings": warnings or [],
    }


def error_body(code: str, message: str, details: Any = None, request_id: str | None = None) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": request_id or "",
        }
    }


def new_request_id(incoming: str | None = None) -> str:
    if incoming and len(incoming) <= 64 and all(c.isalnum() or c in "-_" for c in incoming):
        return incoming
    return "req_" + uuid.uuid4().hex[:16]