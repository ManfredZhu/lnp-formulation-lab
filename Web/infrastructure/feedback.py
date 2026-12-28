# -*- coding: utf-8 -*-
"""科学问题反馈队列与可选邮件投递。

未配置邮件时：写入本地/容器临时 JSONL 队列（不保存完整用户配方，不写 IP）。
配置邮箱后：提交反馈时同步发送邮件给管理员；发送失败仍保留队列，不丢反馈。
"""
from __future__ import annotations

import json
import os
import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

from .errors import APIError

CATEGORIES = {
    "scientific_issue": "科学解释 / 边界表述问题",
    "data_error": "数据冲突 / 单位歧义",
    "usability": "页面 / 交互问题",
    "other": "其他",
}


def _email_settings() -> dict | None:
    """从环境变量读取反馈邮箱配置；未配置收件人或 SMTP 主机时返回 None。"""
    host = os.environ.get("FEEDBACK_SMTP_HOST", "").strip()
    to_raw = os.environ.get("FEEDBACK_EMAIL_TO", "").strip()
    if not host or not to_raw:
        return None
    user = os.environ.get("FEEDBACK_SMTP_USER", "").strip()
    password = os.environ.get("FEEDBACK_SMTP_PASSWORD", "").strip()
    sender = os.environ.get("FEEDBACK_EMAIL_FROM", "").strip() or user
    if not sender:
        return None
    try:
        port = int(os.environ.get("FEEDBACK_SMTP_PORT", "465").strip() or "465")
    except ValueError:
        port = 465
    security = os.environ.get("FEEDBACK_SMTP_SECURITY", "").strip().lower()
    if not security:
        security = "ssl" if port == 465 else "starttls"
    recipients = [x.strip() for x in to_raw.split(",") if x.strip()]
    if not recipients:
        return None
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "sender": sender,
        "recipients": recipients,
        "security": security,
    }


def send_feedback_email(entry: dict, settings: dict) -> bool:
    """通过 SMTP 发送反馈邮件；成功返回 True，失败抛异常由调用方降级。"""
    category = entry.get("category", "other")
    category_label = CATEGORIES.get(category, category)
    received = entry.get("received_at", "")
    reference = entry.get("reference") or "未填写"
    msg = EmailMessage()
    msg["Subject"] = f"[LNP 反馈] {category_label}"
    msg["From"] = formataddr(("LNP Formulation Lab", settings["sender"]))
    msg["To"] = ", ".join(settings["recipients"])
    msg.set_content(
        "\n".join([
            "LNP Formulation Lab 收到一条用户反馈：",
            "",
            f"类别：{category_label}",
            f"相关页面或指标：{reference}",
            f"提交时间（UTC）：{received}",
            f"应用版本：{entry.get('app_version', '')}",
            f"请求编号：{entry.get('request_id', '')}",
            "",
            "反馈内容：",
            str(entry.get("message", "")),
            "",
            "（此邮件由网站反馈表单自动发送，直接回复即可联系反馈内容中的提交者，但系统未记录其邮箱。）",
        ])
    )
    timeout = 10
    if settings["security"] == "ssl":
        with smtplib.SMTP_SSL(settings["host"], settings["port"], timeout=timeout, context=ssl.create_default_context()) as smtp:
            if settings["user"]:
                smtp.login(settings["user"], settings["password"])
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(settings["host"], settings["port"], timeout=timeout) as smtp:
            if settings["security"] == "starttls":
                smtp.starttls(context=ssl.create_default_context())
            if settings["user"]:
                smtp.login(settings["user"], settings["password"])
            smtp.send_message(msg)
    return True


def submit_feedback(runtime_dir: Path, payload: dict, app_version: str, request_id: str) -> dict:
    if not isinstance(payload, dict):
        raise APIError("VALIDATION_ERROR", "反馈必须是 JSON 对象", 422)
    category = str(payload.get("category", "other")).strip()
    message = str(payload.get("message", "")).strip()
    reference = str(payload.get("reference", "")).strip()[:200]
    if category not in CATEGORIES:
        raise APIError("VALIDATION_ERROR", f"category 必须为 {sorted(CATEGORIES)} 之一", 422)
    if len(message) < 5:
        raise APIError("VALIDATION_ERROR", "message 至少 5 个字符", 422)
    if len(message) > 2000:
        raise APIError("VALIDATION_ERROR", "message 最长 2000 字符", 422)
    runtime_dir = Path(runtime_dir)
    runtime_dir.mkdir(parents=True, exist_ok=True)
    queue_path = runtime_dir / "feedback_queue.jsonl"
    entry = {
        "received_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "request_id": request_id,
        "app_version": app_version,
        "category": category,
        "message": message,
        "reference": reference,
        "status": "pending_review",
        "persistence": "ephemeral_container_local_jsonl",
    }
    with open(queue_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    email_delivered = False
    email_configured = False
    settings = _email_settings()
    if settings:
        email_configured = True
        try:
            email_delivered = send_feedback_email(entry, settings)
        except Exception:
            email_delivered = False

    return {
        "accepted": True,
        "ticket_id": "fb_" + request_id[-12:],
        "status": "pending_review",
        "email_configured": email_configured,
        "email_delivered": email_delivered,
        "note": (
            "反馈已收到并发送至管理员邮箱。请勿提交个人敏感信息。"
            if email_delivered
            else "反馈已进入本地/容器临时队列；由于平台文件系统不保证持久化，不会保证长期保存。请勿提交个人敏感信息。"
        ),
    }
