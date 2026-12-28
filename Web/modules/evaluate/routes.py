# -*- coding: utf-8 -*-
from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, render_template, request

from infrastructure.errors import APIError
from infrastructure.http import read_json_body
from schemas.api import ok
from schemas.prediction_record import validate_prediction_record

evaluate_bp = Blueprint("evaluate", __name__, url_prefix="/evaluate")
evaluate_api_bp = Blueprint("evaluate_api", __name__, url_prefix="/api/v1")


def _svc():
    return current_app.extensions["lnp"]["services"]["evaluate"]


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


DEFAULT_FORM = {
    "ionizable_lipid": "SM-102", "ionizable_lipid_mol_pct": 50,
    "helper_lipid": "DSPC(C18:0)", "helper_lipid_mol_pct": 10,
    "sterol": "Cholesterol", "sterol_mol_pct": 38.5,
    "peg_lipid": "DMG(C14:0)-PEG2000", "peg_lipid_mol_pct": 1.5,
    "np_ratio": 6, "buffer_ph": 4, "flow_rate_ratio": 3, "total_flow_rate": 12,
    "mixing_method": "microfluidic (NanoAssemblr Ignite)",
}


@evaluate_bp.route("")
def index():
    ext = current_app.extensions["lnp"]
    lipids = ext["lipid_registry"]
    targets = ext["target_registry"]
    options = {
        "Ionizable": lipids.list_by_class("Ionizable"),
        "Helper": lipids.list_by_class("Helper"),
        "Sterol": lipids.list_by_class("Sterol"),
        "PEG-lipid": lipids.list_by_class("PEG-lipid"),
        "Additional": lipids.list_by_class("Additional"),
    }
    model_targets = [t for t in targets.list() if t.get("model_id")]
    defaults = dict(DEFAULT_FORM)
    return render_template(
        "evaluate.html", active="evaluate", options=options, targets=targets.list(),
        model_targets=model_targets, defaults=defaults,
    )


def _extract_input(body: dict) -> tuple[dict, dict]:
    if "input" in body:
        inp = body["input"]
        if not isinstance(inp, dict):
            raise APIError("VALIDATION_ERROR", "input 必须为 JSON 对象", 422)
    else:
        opts = {"options", "include_sensitivity", "targets"}
        inp = {k: v for k, v in body.items() if k not in opts}
    opts = body.get("options") if isinstance(body.get("options"), dict) else {}
    merged = dict(body)
    merged.update(opts)
    return inp, merged


@evaluate_api_bp.route("/input-preview", methods=["POST"])
def api_input_preview():
    body = read_json_body()
    inp, _ = _extract_input(body)
    preview = _svc().preview(inp)
    return jsonify(ok(preview, meta=_meta()))


@evaluate_api_bp.route("/evaluate", methods=["POST"])
def api_evaluate():
    body = read_json_body()
    inp, opts = _extract_input(body)
    include_sensitivity = opts.get("include_sensitivity", True)
    if not isinstance(include_sensitivity, bool):
        raise APIError("VALIDATION_ERROR", "include_sensitivity 必须为布尔值", 422)
    requested = opts.get("targets")
    if requested is not None and (not isinstance(requested, list) or not all(isinstance(x, str) for x in requested)):
        raise APIError("VALIDATION_ERROR", "targets 必须为字符串数组", 422)
    svc = _svc()
    from modules.evaluate.service import ValidationErrorPayload
    try:
        result = svc.evaluate(inp, include_sensitivity=include_sensitivity, requested_targets=requested)
    except ValidationErrorPayload as e:
        raise APIError("VALIDATION_ERROR", "输入校验未通过", 422, details={"errors": e.errors, "input_preview": e.preview})
    except RuntimeError as e:
        raise APIError("MODEL_UNAVAILABLE", str(e), 503)
    return jsonify(ok(result, meta=_meta({"app_version": result["app_version"]}), warnings=result.get("warnings", [])))


@evaluate_api_bp.route("/compare", methods=["POST"])
def api_compare():
    body = read_json_body()
    case_a, case_b = body.get("case_a"), body.get("case_b")
    if not isinstance(case_a, dict) or not isinstance(case_b, dict):
        raise APIError("VALIDATION_ERROR", "case_a 与 case_b 必须为 JSON 对象", 422)
    target_keys = body.get("targets")
    if target_keys is not None and (not isinstance(target_keys, list) or not all(isinstance(x, str) for x in target_keys)):
        raise APIError("VALIDATION_ERROR", "targets 必须为字符串数组", 422)
    svc = _svc()
    from modules.evaluate.service import ValidationErrorPayload
    try:
        result = svc.compare(case_a, case_b, target_keys=target_keys)
    except ValidationErrorPayload as e:
        raise APIError("VALIDATION_ERROR", "A/B 对比输入校验未通过", 422, details={"errors": e.errors})
    return jsonify(ok(result, meta=_meta(), warnings=result.get("warnings", [])))


@evaluate_api_bp.route("/prediction-record/validate", methods=["POST"])
def api_validate_record():
    body = read_json_body()
    record = body.get("record", body)
    errors = validate_prediction_record(record)
    data = {"valid": len(errors) == 0, "errors": errors, "schema_version": "prediction-record-v1.0"}
    return jsonify(ok(data, meta=_meta()))