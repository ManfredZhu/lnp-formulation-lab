# -*- coding: utf-8 -*-
"""统一 API 异常。"""
from __future__ import annotations


class APIError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details