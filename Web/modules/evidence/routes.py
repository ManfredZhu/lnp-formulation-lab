# -*- coding: utf-8 -*-
from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, render_template, request, session

from infrastructure.errors import APIError
from infrastructure.security import ensure_csrf_token
from schemas.api import ok

evidence_bp = Blueprint("evidence", __name__, url_prefix="/evidence")
evidence_api_bp = Blueprint("evidence_api", __name__, url_prefix="/api/v1")


def _svc():
    return current_app.extensions["lnp"]["services"]["evidence"]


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


@evidence_bp.route("")
def index():
    svc = _svc()
    data = svc.overview()
    try:
        lit = svc.literature_observations()
    except Exception:
        lit = None
    section = request.args.get("section", "overview")
    return render_template("evidence.html", active="evidence", ev=data, lit=lit, section=section)


@evidence_api_bp.route("/meta")
def api_meta():
    ext = current_app.extensions["lnp"]
    cfg = ext["config"]
    art = ext["artifacts"]
    return jsonify(ok({
        "app_name": cfg.APP_NAME,
        "app_version": cfg.APP_VERSION,
        "api_version": cfg.API_VERSION,
        "schema_version": cfg.SCHEMA_VERSION,
        "dataset_version": art.dataset_manifest.get("dataset_version"),
        "data_fingerprint": art.dataset_manifest.get("fingerprint", {}).get("sha12"),
        "feature_flags": ext["features"],
        "limits": {k: v for k, v in ext["limits"].items() if k not in ("max_concurrent_tasks",)},
        "csrf_token": ensure_csrf_token(session),
    }, meta=_meta()))


@evidence_api_bp.route("/targets")
def api_targets():
    ext = current_app.extensions["lnp"]
    return jsonify(ok({
        "registry_version": ext["target_registry"].version,
        "targets": ext["target_registry"].list(),
    }, meta=_meta()))


@evidence_api_bp.route("/lipids")
def api_lipids():
    ext = current_app.extensions["lnp"]
    return jsonify(ok(ext["lipid_registry"].as_public_dict(), meta=_meta()))


@evidence_api_bp.route("/evidence/overview")
def api_overview():
    return jsonify(ok(_svc().overview(), meta=_meta()))


@evidence_api_bp.route("/evidence/model-card/<path:target_key>")
def api_model_card(target_key):
    try:
        data = _svc().model_card(target_key)
    except LookupError as e:
        raise APIError("NOT_FOUND", str(e), 404)
    return jsonify(ok(data, meta=_meta()))


@evidence_api_bp.route("/evidence/exploratory-oof/<path:target_key>")
def api_exploratory_oof(target_key):
    try:
        data = _svc().exploratory_oof(target_key)
    except LookupError as e:
        raise APIError("NOT_FOUND", str(e), 404)
    return jsonify(ok(data, meta=_meta()))


@evidence_api_bp.route("/evidence/oof/<path:target_key>")
def api_oof(target_key):
    try:
        data = _svc().oof(target_key)
    except LookupError as e:
        raise APIError("NOT_FOUND", str(e), 404)
    return jsonify(ok(data, meta=_meta()))


@evidence_api_bp.route("/evidence/audit")
def api_audit():
    return jsonify(ok(_svc().audit(), meta=_meta()))


@evidence_api_bp.route("/evidence/algorithm-comparisons")
def api_algorithm_comparisons():
    return jsonify(ok(_svc().algorithm_comparisons(), meta=_meta()))


@evidence_api_bp.route("/evidence/algorithm-comparisons/<target_key>/<task>")
def api_algorithm_comparison(target_key, task):
    try:
        data = _svc().algorithm_comparison(target_key, task)
    except LookupError as e:
        raise APIError("NOT_FOUND", str(e), 404)
    return jsonify(ok(data, meta=_meta()))


@evidence_api_bp.route("/evidence/literature-observations")
def api_literature_observations():
    return jsonify(ok(_svc().literature_observations(), meta=_meta()))

