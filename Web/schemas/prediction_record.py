# -*- coding: utf-8 -*-
"""Prediction Record 构建与校验（无服务器持久化；客户端下载/重放）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

RECORD_SCHEMA_VERSION = "prediction-record-v1.0"


def canonical_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def hash_obj(obj) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def build_prediction_record(
    *,
    app_version: str,
    dataset_version: str,
    input_raw: dict,
    input_normalized: dict,
    derived_fields: dict,
    predictions: list[dict],
    scores: dict | None = None,
) -> dict:
    created_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    model_versions = {
        p["target_key"]: {
            "model_id": p["model"]["model_id"],
            "version": p["model"]["version"],
            "artifact_sha256": p["model"]["artifact_sha256"],
            "feature_schema_version": p["model"]["feature_schema_version"],
            "status": p["model"]["status"],
        }
        for p in predictions
    }
    reproducibility_payload = {
        "input_normalized": input_normalized,
        "derived_fields": derived_fields,
        "model_versions": model_versions,
        "dataset_version": dataset_version,
    }
    fingerprint = hash_obj(reproducibility_payload)
    record_id = "pr_" + fingerprint[:20]
    record = {
        "schema_version": RECORD_SCHEMA_VERSION,
        "record_id": record_id,
        "created_at": created_at,
        "app_version": app_version,
        "dataset_version": dataset_version,
        "input_raw": input_raw,
        "input_normalized": input_normalized,
        "derived_fields": derived_fields,
        "model_versions": model_versions,
        "predictions": [
            {
                "target_key": p["target_key"],
                "label": p["label"],
                "value": p["value"],
                "unit": p["unit"],
                "readiness": p["readiness"],
                "model_id": p["model"]["model_id"],
                "model_version": p["model"]["version"],
                "artifact_sha256": p["model"]["artifact_sha256"],
                "model_status": p["model"]["status"],
                "domain_status": p["domain"]["status"],
                "domain": {
                    "status": p["domain"]["status"],
                    "distance": p["domain"]["distance"],
                    "thresholds": p["domain"]["thresholds"],
                },
                "filled_fields": p["input_completeness"]["auto_filled"],
                "sensitivity_status": p["stability"].get("status") if p.get("stability") else None,
                "sensitivity_max_normalized_spread": p["stability"].get("max_normalized_spread") if p.get("stability") else None,
                "sensitivity_protocol_version": p["stability"].get("protocol_version") if p.get("stability") else None,
                "sensitivity": {
                    "status": p["stability"].get("status") if p.get("stability") else None,
                    "max_normalized_spread": p["stability"].get("max_normalized_spread") if p.get("stability") else None,
                    "protocol_version": p["stability"].get("protocol_version") if p.get("stability") else None,
                },
            }
            for p in predictions
        ],
        "reproducibility": {
            "request_fingerprint_sha256": fingerprint,
            "dataset_version": dataset_version,
            "deterministic_inference": True,
            "preprocess_version": "preprocess-v1.0",
            "ad_config_version": "ad-v1.0",
            "sensitivity_version": "sensitivity-v1.0",
            "note": "相同 input_normalized、derived_fields、模型产物与数据集版本应产生相同预测值。",
        },
        "limitations": [
            "四项理化模型均仅作探索性参考：包封率已有一定候选排序能力但逐折波动较大，粒径、PDI、Zeta 信号较弱；预测值不构成定量实验依据。",
            "适用域状态与敏感性诊断不构成预测区间或可信度百分比。",
            "服务端不保存完整配方；本记录仅由你主动下载或分享。",
        ],
    }
    if scores is not None:
        record["scores"] = scores
    return record


def validate_prediction_record(record: dict) -> list[str]:
    errors = []
    if not isinstance(record, dict):
        return ["记录必须是 JSON 对象"]
    for k in ("schema_version", "record_id", "created_at", "app_version", "dataset_version",
              "input_normalized", "derived_fields", "model_versions", "predictions", "reproducibility"):
        if k not in record:
            errors.append(f"缺少字段：{k}")
    if record.get("schema_version") != RECORD_SCHEMA_VERSION:
        errors.append(f"schema_version 必须为 {RECORD_SCHEMA_VERSION}")
    preds = record.get("predictions")
    if not isinstance(preds, list) or not preds:
        errors.append("predictions 必须为非空数组")
    else:
        for i, p in enumerate(preds):
            for k in ("target_key", "model_id", "model_version", "artifact_sha256", "value", "unit", "readiness", "domain_status", "filled_fields", "sensitivity_protocol_version"):
                if k not in p:
                    errors.append(f"predictions[{i}] 缺少字段：{k}")
            if p.get("readiness") == "Ready" and not p.get("artifact_sha256"):
                errors.append(f"predictions[{i}] Ready 模型必须带 artifact_sha256")
    repro = record.get("reproducibility")
    if not isinstance(repro, dict):
        errors.append("reproducibility 必须为对象")
    else:
        for k in ("request_fingerprint_sha256", "dataset_version", "deterministic_inference"):
            if k not in repro:
                errors.append(f"reproducibility 缺少字段：{k}")
    return errors


def normalize_prediction_record(payload: dict, predictions: list[dict]) -> dict:
    """把 API 返回的详细预测压缩成稳定的记录结构。"""
    return build_prediction_record(
        app_version=payload["app_version"],
        dataset_version=payload["dataset_version"],
        input_raw=payload["input_raw"],
        input_normalized=payload["input_normalized"],
        derived_fields=payload["derived_fields"],
        predictions=predictions,
    )