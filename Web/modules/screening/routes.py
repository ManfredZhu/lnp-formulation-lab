# -*- coding: utf-8 -*-
from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, render_template

from infrastructure.errors import APIError
from infrastructure.http import read_json_body
from infrastructure.task_provider import TaskBusyError, TaskTimeoutError
from schemas.api import ok

screening_bp = Blueprint("screening", __name__, url_prefix="/screening")
screening_api_bp = Blueprint("screening_api", __name__, url_prefix="/api/v1")


def _svc():
    return current_app.extensions["lnp"]["services"]["screening"]


def _meta(extra: dict | None = None) -> dict:
    cfg = current_app.extensions["lnp"]["config"]
    art = current_app.extensions["lnp"]["artifacts"]
    out = {
        "request_id": getattr(g, "request_id", ""),
        "api_version": cfg.API_VERSION,
        "dataset_version": art.dataset_manifest.get("dataset_version"),
    }
    if extra:
        out.update(extra)
    return out


@screening_bp.route("")
def index():
    ext = current_app.extensions["lnp"]
    lr = ext["lipid_registry"]
    options = {
        "Ionizable": lr.list_by_class("Ionizable"),
        "Helper": lr.list_by_class("Helper"),
        "Sterol": lr.list_by_class("Sterol"),
        "PEG-lipid": lr.list_by_class("PEG-lipid"),
        "Additional": lr.list_by_class("Additional"),
    }
    model_targets = [t for t in ext["target_registry"].list() if t.get("model_id")]
    defaults = {
        "ionizable": ["SM-102", "ALC-0315", "DLin-MC3-DMA"],
        "helper": ["DSPC(C18:0)", "DOPE"],
        "sterol": "Cholesterol",
        "peg": "DMG(C14:0)-PEG2000",
        "extra": "",
        "rank_by": "phys:ee_pct",
    }
    efficacy_targets = [
        t for t in ext["model_provider"].exploratory_registry().get("targets", [])
        if t.get("available")
    ]
    return render_template("screening.html", active="screening", options=options,
                           model_targets=model_targets, efficacy_targets=efficacy_targets,
                           defaults=defaults)


@screening_api_bp.route("/screening", methods=["POST"])
def api_screening():
    ext = current_app.extensions["lnp"]
    if not ext["features"].get("screening", False):
        raise APIError("FEATURE_DISABLED", "Candidate Explorer 当前未启用", 403)
    body = read_json_body()
    payload = body.get("input", body) if isinstance(body, dict) else body
    svc = _svc()
    from modules.screening.service import ScreeningValidationError
    try:
        result = ext["tasks"].run(svc.run, payload, timeout=float(ext["limits"].get("task_timeout_seconds", 30)))
    except ScreeningValidationError as e:
        raise APIError("VALIDATION_ERROR", "筛选参数校验未通过", 422, details={"errors": e.errors})
    except TaskBusyError as e:
        raise APIError("TASK_BUSY", str(e), 429)
    except TaskTimeoutError as e:
        raise APIError("TASK_TIMEOUT", str(e), 504)
    return jsonify(ok(result, meta=_meta({"task": ext["tasks"].stats()}), warnings=result["meta"].get("notes", [])))