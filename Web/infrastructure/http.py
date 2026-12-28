# -*- coding: utf-8 -*-
from __future__ import annotations

import json

from flask import current_app, request

from .errors import APIError


def read_json_body() -> dict:
    limits = current_app.extensions["lnp"]["limits"]
    max_bytes = int(limits.get("max_request_body_bytes", 65536))
    raw = request.get_data(cache=True)
    if len(raw) > max_bytes:
        raise APIError("PAYLOAD_TOO_LARGE", f"请求体超过上限 {max_bytes} 字节", 413)
    if not raw:
        raise APIError("EMPTY_BODY", "请求体不能为空", 400)
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as e:
        raise APIError("INVALID_JSON", f"JSON 解析失败：{e}", 400)
    if not isinstance(data, dict):
        raise APIError("INVALID_JSON", "请求体必须是 JSON 对象", 400)
    return data