# -*- coding: utf-8 -*-
from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit

from flask import Blueprint, current_app, g, jsonify, render_template, request

from schemas.api import ok
from .service import DEFAULT_SORT, UI_SORT_VALUES

explore_bp = Blueprint("explore", __name__, url_prefix="/explore")
explore_api_bp = Blueprint("explore_api", __name__, url_prefix="/api/v1/explore")

_FILTER_LABELS = {
    "q": "搜索", "reference": "文献", "ionizable": "可电离脂质", "helper": "辅助脂质",
    "sterol": "甾醇", "peg": "PEG 脂质", "extra": "额外组分", "route": "递送途径", "target_family": "读数类型",
}
def _option_label(items, value, key="value"):
    for item in items or []:
        if isinstance(item, dict) and str(item.get(key)) == str(value):
            return str(item.get("label", value))
    return str(value)


def _active_filters(filters: dict, options: dict, lang: str = "") -> list[dict]:
    out = []
    for key in ["q", "reference", "ionizable", "helper", "sterol", "peg", "extra", "route", "target_family"]:
        value = filters.get(key)
        if value in (None, ""):
            continue
        if key == "reference":
            display = _option_label(options.get("references"), value)
        elif key == "route":
            display = _option_label(options.get("route_options"), value)
        elif key == "target_family":
            display = _option_label(options.get("target_family_options"), value)
        else:
            display = str(value)
        params = {
            k: str(v) for k, v in filters.items()
            if k not in (key, "page") and v not in (None, "")
            and not (k == "sort" and v == "reference_id")
            and not (k == "order" and v == "asc")
        }
        if lang == "en":
            params["lang"] = "en"
        remove_url = "/explore" + ("?" + urlencode(params) if params else "")
        out.append({"key": key, "label": _FILTER_LABELS.get(key, key), "value": display, "remove_url": remove_url})
    return out


def _svc():
    return current_app.extensions["lnp"]["services"]["explore"]


def _compare_back_href(ids: list[str]) -> str:
    """Build a safe return URL to the explore list preserving filters and selection."""
    raw = request.args.get("back", "")
    qs = []
    if raw:
        parts = urlsplit(raw)
        if not parts.scheme and not parts.netloc and parts.path in ("/explore", "/explore/"):
            qs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                  if k not in ("compare_ids", "lang")]
    if request.args.get("lang") == "en":
        qs.append(("lang", "en"))
    qs.extend(("compare_ids", i) for i in ids[:3])
    return "/explore" + ("?" + urlencode(qs) if qs else "")


def _meta(extra: dict | None = None) -> dict:
    cfg = current_app.extensions["lnp"]["config"]
    svc = _svc()
    out = {
        "request_id": getattr(g, "request_id", ""),
        "api_version": cfg.API_VERSION,
        "dataset_version": svc.artifacts.dataset_manifest.get("dataset_version"),
    }
    if extra:
        out.update(extra)
    return out


@explore_bp.route("")
def index():
    svc = _svc()
    requested_sort = request.args.get("sort", "") or DEFAULT_SORT
    if requested_sort not in UI_SORT_VALUES:
        requested_sort = DEFAULT_SORT
    filters = {
        "q": request.args.get("q", ""),
        "reference": request.args.get("reference", ""),
        "ionizable": request.args.get("ionizable", ""),
        "helper": request.args.get("helper", ""),
        "sterol": request.args.get("sterol", ""),
        "peg": request.args.get("peg", ""),
        "extra": request.args.get("extra", ""),
        "route": request.args.get("route", ""),
        "target_family": request.args.get("target_family", ""),
        "sort": requested_sort,
        "page": request.args.get("page", 1),
        "per_page": request.args.get("per_page", 5),
    }
    result = svc.list_formulations(filters)
    filters["sort"] = result["sort"]["field"]
    options = svc.filter_options()
    sort_groups = svc.sort_groups(filters.get("route", ""), filters.get("target_family", ""))
    per_page = result["pagination"]["per_page"]
    filters["per_page"] = per_page
    base = {k: v for k, v in filters.items() if v not in (None, "")}
    page_lang_param = "en" if request.args.get("lang") == "en" else ""
    if page_lang_param:
        base["lang"] = "en"
    def page_url(page, size=None):
        params = dict(base)
        params["page"] = page
        if size is not None:
            params["per_page"] = size
        return "/explore?" + urlencode(params)
    page = result["pagination"]["page"]
    pages = result["pagination"]["pages"]
    pagination = {
        "per_page": per_page,
        "prev_url": page_url(page - 1) if page > 1 else None,
        "next_url": page_url(page + 1) if page < pages else None,
        "page_links": [{"page": p, "url": page_url(p), "current": p == page}
                       for p in range(max(1, page - 2), min(pages, page + 2) + 1)],
        "per_page_options": [
            {"size": size, "url": page_url(1, size), "current": size == per_page}
            for size in (5, 10, 25, 50, 75, 100)
        ],
    }
    active_filters = _active_filters(filters, options, page_lang_param)
    return render_template(
        "explore.html", active="explore", result=result, options=options,
        filters=filters, pagination=pagination, sort_groups=sort_groups,
        active_filters=active_filters,
    )


@explore_bp.route("/compare")
def compare():
    ids = request.args.getlist("ids")
    error = None
    data = None
    if not ids:
        error = "请从 Explore 列表中选择 1–3 个配方进行比较。"
    else:
        try:
            data = _svc().compare(ids)
        except ValueError as e:
            error = str(e)
        except LookupError as e:
            error = str(e)
    return render_template("compare.html", active="explore", data=data, error=error, ids=ids,
                           back_href=_compare_back_href(ids))


@explore_bp.route("/combinations")
def combinations():
    q = request.args.get("q", "")
    data = _svc().combinations(q)
    return render_template("combinations.html", active="explore", data=data, q=q)


# 注意：通配路径放在路由最后
@explore_bp.route("/<path:formula_id>")
def detail(formula_id):
    try:
        data = _svc().get_detail(formula_id)
    except LookupError as e:
        return render_template("404.html", active="explore", message=str(e)), 404
    return render_template("formula.html", active="explore", data=data)


@explore_api_bp.route("/filters")
def api_filters():
    return jsonify(ok(_svc().filter_options(), meta=_meta()))


@explore_api_bp.route("/formulations")
def api_formulations():
    filters = {k: v for k, v in request.args.items()}
    result = _svc().list_formulations(filters)
    return jsonify(ok(result, meta=_meta(result["pagination"]), warnings=result.get("notes", [])))


@explore_api_bp.route("/formulations/<path:formula_id>")
def api_formulation_detail(formula_id):
    try:
        data = _svc().get_detail(formula_id)
    except LookupError as e:
        from infrastructure.errors import APIError
        raise APIError("NOT_FOUND", str(e), 404)
    return jsonify(ok(data, meta=_meta()))


@explore_api_bp.route("/combinations")
def api_combinations():
    q = request.args.get("q", "")
    return jsonify(ok(_svc().combinations(q), meta=_meta()))