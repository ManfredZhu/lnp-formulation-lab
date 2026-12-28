# -*- coding: utf-8 -*-
"""Explore 模块：文献配方浏览、详情、比较与三脂质组合。"""
from __future__ import annotations

import math
import re

import pandas as pd

from infrastructure.serialize import clean_json


READOUT_FIELDS = [
    "row_id", "arm_type", "target_family", "assay_family", "cell_line", "cell_line_type",
    "mrna_payload", "nucleoside_modification", "in_vitro_dose_ug", "in_vitro_timepoint_h",
    "in_vivo_dose_ug", "in_vivo_dose_mgkg", "in_vivo_timepoint_h", "rlu_assay_method",
    "in_vitro_rlu_raw", "in_vitro_rlu_norm", "iv_rlu_raw", "iv_rlu_norm",
    "sc_rlu_raw", "sc_rlu_norm", "im_rlu_raw", "im_rlu_norm",
    "relative_efficacy", "efficacy_norm_method", "efficacy_direction", "alt_readout_value", "alt_readout_type",
    "size_nm", "size_nm_n", "pdi", "pdi_n", "ee_pct", "ee_pct_n",
    "zeta_potential_mv", "zeta_potential_mv_n", "size_method", "ee_method",
    "source_location", "source_type", "notes", "provenance",
]

COMPOSITION_FIELDS = [
    "ionizable_lipid", "ionizable_lipid_mol_pct", "helper_lipid", "helper_lipid_mol_pct",
    "sterol", "sterol_mol_pct", "peg_lipid", "peg_lipid_mol_pct",
    "extra_lipid", "extra_lipid_mol_pct", "lipid_ratio_text", "n_lipid_species",
    "mol_pct_sum", "mol_pct_complete", "mol_pct_sums_to_100",
]

PROCESS_FIELDS = [
    "total_lipid_conc_mm", "pka", "xlogp3_aa", "molecular_weight", "tpsa", "hbd_count", "hba_count",
    "ester_bond", "ester_bond_class", "aqueous_solution", "buffer_ph", "np_ratio",
    "flow_rate_ratio", "total_flow_rate", "final_solution", "mixing_method",
    "mrna_payload", "nucleoside_modification",
]

DEFAULT_SORT = "size_nm"
SORT_GROUPS = [
    {
        "key": "phys",
        "label": "理化性质",
        "options": [
            {"value": "size_nm", "label": "粒径（小→大）", "family": "", "route": ""},
            {"value": "pdi", "label": "PDI（低→高）", "family": "", "route": ""},
            {"value": "ee_pct", "label": "包封率（高→低）", "family": "", "route": ""},
            {"value": "zeta_potential_mv", "label": "Zeta 电位（低→高）", "family": "", "route": ""},
        ],
    },
    {
        "key": "efficacy",
        "label": "效力",
        "options": [
            {"value": "eff:in_vitro", "label": "体外表达（高→低）", "family": "expression",
             "route": "in_vitro", "target_key": "efficacy:in_vitro"},
            {"value": "eff:im", "label": "肌注表达（高→低）", "family": "expression",
             "route": "im", "target_key": "efficacy:im"},
            {"value": "eff:iv", "label": "静脉表达（高→低）", "family": "expression",
             "route": "iv", "target_key": "efficacy:iv"},
            {"value": "eff:silencing_in_vitro", "label": "体外沉默（高→低）", "family": "silencing",
             "route": "in_vitro", "target_key": "efficacy:silencing_in_vitro"},
            {"value": "eff:functional_humoral", "label": "体液免疫（高→低）", "family": "functional",
             "route": "", "target_key": "efficacy:functional_humoral"},
            {"value": "eff:functional_cellular", "label": "细胞免疫（高→低）", "family": "functional",
             "route": "", "target_key": "efficacy:functional_cellular"},
        ],
    },
]
SORT_OPTIONS = [opt for group in SORT_GROUPS for opt in group["options"]]
SORT_OPTION_MAP = {opt["value"]: opt for opt in SORT_OPTIONS}
UI_SORT_VALUES = set(SORT_OPTION_MAP)
EFFICACY_SORT_VALUES = {
    opt["value"] for opt in SORT_OPTIONS if opt.get("target_key")
}
_SORT_DEFAULT_ORDER = {
    "reference_id": "asc", "formula_id": "asc", "n_rows": "desc",
    "size_nm": "asc", "pdi": "asc", "ee_pct": "desc", "zeta_potential_mv": "asc",
    **{value: "desc" for value in EFFICACY_SORT_VALUES},
}
VALID_SORTS = {
    "reference_id": "reference_id", "formula_id": "formula_id", "n_rows": "n_rows",
    "size_nm": "size_nm", "pdi": "pdi", "ee_pct": "ee_pct", "zeta_potential_mv": "zeta_potential_mv",
    **{opt["value"]: f"_sort_{opt['value']}" for opt in SORT_OPTIONS if opt.get("target_key")},
}
_INVALID_LIPID_VALUES = {"", "N.A.", "NA", "None", "nan", "<NA>", "n.a."}


def _sort_option_compatible(opt: dict, route: str = "", family: str = "") -> bool:
    """排序项与递送途径/读数类型是否匹配；理化排序始终可用。"""
    if not opt.get("family"):
        return True
    fam = str(family or "").strip()
    rt = str(route or "").strip()
    if rt == "none":
        return False
    if fam and fam != opt["family"]:
        return False
    need_route = str(opt.get("route") or "").strip()
    if rt:
        if need_route:
            return rt == need_route
        # 体液/细胞免疫终点不区分给药途径，但不属于体外读数
        return rt != "in_vitro"
    return True


def _formula_display_name(row) -> str:
    """面向用户的配方名称：用脂质组成本身表示，不暴露内部编号。"""
    parts = []
    for col in ("ionizable_lipid", "helper_lipid", "sterol", "peg_lipid", "extra_lipid"):
        val = row.get(col)
        text = "" if val is None else str(val).strip()
        if text not in _INVALID_LIPID_VALUES:
            parts.append(text)
    if parts:
        return " · ".join(parts)
    if str(row.get("arm_type") or "").strip() == "control":
        return "对照配方（组成未注明）"
    return "配方（组成未注明）"

ROUTE_OPTIONS = [
    {"value": "in_vitro", "label": "体外（in vitro）"},
    {"value": "im", "label": "肌肉注射（i.m.）"},
    {"value": "sc", "label": "皮下注射（s.c.）"},
    {"value": "iv", "label": "静脉注射（i.v.）"},
    {"value": "none", "label": "未报告"},
]
ROUTE_SHORT_LABELS = {"in_vitro": "体外", "im": "肌肉注射", "sc": "皮下注射", "iv": "静脉注射", "none": "未报告"}
TARGET_FAMILY_OPTIONS = [
    {"value": "expression", "label": "表达（expression）"},
    {"value": "silencing", "label": "沉默（silencing）"},
    {"value": "functional", "label": "功能（functional）"},
    {"value": "uptake_feature", "label": "摄取 / 特征（uptake_feature）"},
    {"value": "none", "label": "无读数"},
]
ROUTE_SEARCH_TEXT = {
    "in_vitro": "体外 in vitro",
    "im": "肌肉注射 肌注 in vivo i.m. im",
    "sc": "皮下注射 皮下 in vivo s.c. sc",
    "iv": "静脉注射 静脉 in vivo i.v. iv",
    "none": "未报告",
}
SEARCH_ALIASES = {
    "胆固醇": ["cholesterol"],
    "chol": ["cholesterol"],
}


EFFICACY_FAMILY_ORDER = ["expression", "silencing", "functional", "uptake_feature"]
EFFICACY_FAMILY_LABELS = {
    "expression": "表达",
    "silencing": "沉默",
    "functional": "功能 / 免疫",
    "uptake_feature": "摄取 / 特征",
}
EFFICACY_FAMILY_NOTES = {
    "expression": "报告基因、荧光或蛋白表达读数",
    "silencing": "qPCR / 基因沉默；原始读数越低越好，相对效力已翻转方向",
    "functional": "体液或细胞免疫、活力、治疗效果等功能读数",
    "uptake_feature": "细胞摄取或其他特征读数（非效力终点）",
}
EFFICACY_CHANNELS = [
    ("in_vitro", "体外"),
    ("iv", "静脉"),
    ("sc", "皮下"),
    ("im", "肌注"),
]
_EFFICACY_NORM_LABELS = {
    "within_paper_median": "以篇内中位为 1×",
    "within_paper_median_direction_flipped": "以篇内中位为 1× · 方向已统一",
    "reference_arm": "以参照组为 1×",
    "blq": "低于定量下限（BLQ）",
    "none": "未归一化",
}
_SUPERSCRIPT = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")


def _as_float(value):
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _fmt_num(value):
    x = _as_float(value)
    if x is None:
        return "—"
    if x == 0:
        return "0"
    ax = abs(x)
    if ax >= 1e5 or ax < 1e-3:
        s = f"{x:.2e}"
        mant, exp = s.split("e")
        return f"{mant}×10{str(int(exp)).translate(_SUPERSCRIPT)}"
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):,}"
    if ax >= 100:
        return f"{x:,.1f}"
    return f"{x:.4g}"


def _fmt_fixed(value, digits):
    x = _as_float(value)
    if x is None:
        return "—"
    return f"{x:.{digits}f}"


def _fmt_signed(value):
    x = _as_float(value)
    if x is None:
        return "—"
    if abs(x) < 0.0005:
        x = 0.0
    return f"{x:+.3f}"


def _fmt_fold(fold):
    if fold is None:
        return "—"
    if fold >= 1000 or fold < 0.01:
        s = f"{fold:.2e}"
        mant, exp = s.split("e")
        return f"{mant}×10{str(int(exp)).translate(_SUPERSCRIPT)} 倍"
    if fold >= 100:
        return f"{fold:,.0f}×"
    if fold >= 10:
        return f"{fold:.1f}×"
    return f"{fold:.2f}×"


def _fmt_percent_from_fold(fold):
    if fold is None:
        return ""
    pct = (fold - 1.0) * 100.0
    if abs(pct) < 0.05:
        return "较基准 0%"
    if abs(pct) >= 1e5:
        s = f"{pct:.2e}"
        mant, exp = s.split("e")
        sign = "+" if pct >= 0 else "−"
        return f"较基准 {sign}{mant.lstrip('-')}×10{str(int(exp)).translate(_SUPERSCRIPT)}%"
    if abs(pct) < 10:
        num = f"{pct:+.1f}"
    else:
        num = f"{pct:+,.0f}"
    return "较基准 " + num.replace("-", "−") + "%"


def _clean_text(value):
    if value is None:
        return ""
    s = str(value).strip()
    return "" if s in ("", "N.A.", "nan", "None") else s


def _display_readout(m):
    """把一条测量记录的各类读数整理成页面可读的结构（不改原值）。"""
    results = []
    channels = []
    for key, label in EFFICACY_CHANNELS:
        raw = _as_float(m.get(f"{key}_rlu_raw"))
        norm = _as_float(m.get(f"{key}_rlu_norm"))
        if raw is not None:
            channels.append(label)
            results.append({"label": f"{label} RLU", "value": _fmt_num(raw)})
            if norm is not None:
                results.append({"label": f"{label}归一化", "value": _fmt_signed(norm)})
    alt_type = _clean_text(m.get("alt_readout_type"))
    alt_val = _as_float(m.get("alt_readout_value"))
    if alt_val is not None:
        if channels and alt_type:
            alt_label = alt_type
        elif channels:
            alt_label = "其他读数"
        else:
            alt_label = "文献报告值"
        results.append({"label": alt_label, "value": _fmt_num(alt_val)})
    assay = _clean_text(m.get("assay_family"))
    if channels:
        readout = " + ".join(channels) + " RLU"
        assay_sub = assay
    else:
        readout = alt_type or assay or "读数"
        assay_sub = assay if (alt_type and assay and assay != alt_type) else ""
    direction_raw = _clean_text(m.get("efficacy_direction"))
    direction = {
        "higher_better": "原始读数：越高越好",
        "lower_better": "原始读数：越低越好",
    }.get(direction_raw, "")
    norm_method = _clean_text(m.get("efficacy_norm_method")) or "none"
    rel = _as_float(m.get("relative_efficacy"))
    relative = _fmt_signed(rel)
    if rel is None:
        fold = None
        relative_fold = "—"
        relative_percent = ""
    else:
        fold = 10.0 ** rel
        relative_fold = _fmt_fold(fold)
        relative_percent = _fmt_percent_from_fold(fold)
    relative_method = _EFFICACY_NORM_LABELS.get(norm_method, "—")
    show_relative_method = bool(relative_method) and relative_method != "—" and not relative_method.startswith("以篇内中位为 1×")

    dose_parts = []
    for key, unit in (("in_vitro_dose_ug", "µg"), ("in_vivo_dose_mgkg", "mg/kg"), ("in_vivo_dose_ug", "µg")):
        x = _as_float(m.get(key))
        if x is not None:
            dose_parts.append(f"{_fmt_num(x)} {unit}")
    dose = " / ".join(dose_parts) if dose_parts else "—"
    time_parts = []
    for key in ("in_vitro_timepoint_h", "in_vivo_timepoint_h"):
        x = _as_float(m.get(key))
        if x is not None:
            time_parts.append(f"{_fmt_num(x)} h")
            break
    time_text = " / ".join(time_parts) if time_parts else "—"
    model = _clean_text(m.get("cell_line")) or "—"
    payload = _clean_text(m.get("mrna_payload"))
    return {
        "readout": readout,
        "assay": assay_sub,
        "direction": direction,
        "results": results,
        "relative": relative,
        "relative_fold": relative_fold,
        "relative_percent": relative_percent,
        "relative_method": relative_method,
        "show_relative_method": show_relative_method,
        "dose": dose,
        "time": time_text,
        "model": model,
        "payload": payload,
        "notes": _clean_text(m.get("notes")),
    }


def _build_efficacy(measurements: list[dict]) -> dict:
    groups_map = {key: [] for key in EFFICACY_FAMILY_ORDER}
    raw_rows = []
    for m in measurements:
        disp = _display_readout(m)
        fam = _clean_text(m.get("target_family"))
        if fam in groups_map:
            groups_map[fam].append(disp)
        raw_rows.append({
            "family_label": EFFICACY_FAMILY_LABELS.get(fam, "无读数"),
            **disp,
            "size_nm": _fmt_fixed(m.get("size_nm"), 1),
            "pdi": _fmt_fixed(m.get("pdi"), 3),
            "ee_pct": _fmt_fixed(m.get("ee_pct"), 1),
            "zeta_potential_mv": _fmt_fixed(m.get("zeta_potential_mv"), 2),
        })
    groups = []
    for key in EFFICACY_FAMILY_ORDER:
        rows = groups_map[key]
        if rows:
            directions = []
            for r in rows:
                d = (r.get("direction") or "").split("：", 1)[-1]
                if d and d not in directions:
                    directions.append(d)
            groups.append({
                "key": key,
                "label": EFFICACY_FAMILY_LABELS[key],
                "description": EFFICACY_FAMILY_NOTES[key],
                "direction_summary": " · ".join(directions),
                "rows": rows,
            })
    return {
        "groups": groups,
        "families": [{"key": g["key"], "label": g["label"], "n": len(g["rows"])} for g in groups],
        "n_readouts": sum(len(g["rows"]) for g in groups),
        "has_endpoint": any(g["key"] != "uptake_feature" and g["rows"] for g in groups),
        "raw_rows": raw_rows,
    }


def _compact_search(text) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(text).casefold())


class ExploreService:
    def __init__(self, data_provider, artifacts, literature_registry):
        self.data = data_provider
        self.artifacts = artifacts
        self.literature = literature_registry
        self._enriched = None
        self._search_blob = None
        self._search_compact = None
        self._search_compact_short = None

    def _build(self):
        if self._enriched is not None:
            return
        full = self.data.full()
        wide = self.data.wide().copy()
        eff_values = self.data.efficacy_formula_values() if hasattr(self.data, "efficacy_formula_values") else {}
        for opt in SORT_OPTIONS:
            target_key = opt.get("target_key")
            if not target_key:
                continue
            series = eff_values.get(target_key)
            if series is None:
                wide[f"_sort_{opt['value']}"] = pd.NA
            else:
                wide[f"_sort_{opt['value']}"] = wide["formula_id"].map(series)
        route_rows = {}
        cell_rows = {}
        arm_rows = {}
        target_rows = {}
        for fid, sub in full.groupby("formula_id", sort=False):
            routes = []
            if sub["in_vitro_rlu_raw"].notna().any() or sub["in_vitro_rlu_norm"].notna().any():
                routes.append("in_vitro")
            for ch in ["im", "sc", "iv"]:
                col = f"{ch}_rlu_raw"
                if col in sub.columns and (sub[col].notna().any() or sub[f"{ch}_rlu_norm"].notna().any()):
                    routes.append(ch)
            if not routes:
                routes = ["none"]
            route_rows[fid] = routes
            cells = [str(x) for x in sub["cell_line"].dropna().unique() if str(x).strip() not in ("", "N.A.")]
            cell_rows[fid] = sorted(cells)
            arm_rows[fid] = "control" if (sub["arm_type"].astype(str) == "control").any() else "test"
            fams = sorted([str(x) for x in sub["target_family"].dropna().unique() if str(x).strip() not in ("", "N.A.")])
            target_rows[fid] = fams
        wide["reference_label"] = wide["reference_id"].apply(lambda x: f"P{int(x):02d}")
        wide["route_labels"] = wide["formula_id"].map(lambda x: route_rows.get(x, ["none"]))
        wide["cell_lines"] = wide["formula_id"].map(lambda x: cell_rows.get(x, []))
        wide["arm_type"] = wide["formula_id"].map(lambda x: arm_rows.get(x, "test"))
        wide["target_family_list"] = wide["formula_id"].map(lambda x: target_rows.get(x, []))
        wide["route_text"] = wide["route_labels"].apply(lambda x: ", ".join(x))
        wide["route_search_text"] = wide["route_labels"].apply(
            lambda xs: " ".join(ROUTE_SEARCH_TEXT.get(str(x), str(x)) for x in xs))
        wide["cell_lines_text"] = wide["cell_lines"].apply(lambda x: "; ".join(x))
        wide["formula_id_lower"] = wide["formula_id"].astype(str).str.casefold()
        wide["reference_title"] = wide["reference_id"].apply(self._reference_title)
        wide["payload_search_text"] = wide["mrna_payload"].fillna("").astype(str).apply(
            lambda x: (x + " mrna mRNA 载荷") if x.strip() and x.strip() not in ("N.A.", "nan") else "")
        blob_cols = [
            "formula_id", "reference_label", "reference_short", "reference_title",
            "ionizable_lipid", "helper_lipid", "sterol", "peg_lipid", "extra_lipid",
            "cell_lines_text", "route_text", "route_search_text", "lipid_ratio_text",
            "mrna_payload", "payload_search_text", "nucleoside_modification", "mixing_method",
        ]
        blob = wide["formula_id"].astype(str)
        for c in blob_cols[1:]:
            if c in wide.columns:
                blob = blob + " \u241f " + wide[c].fillna("").astype(str)
        self._search_blob = blob.str.casefold()
        self._search_compact = self._search_blob.str.replace(r"[^0-9a-z\u4e00-\u9fff]+", "", regex=True)
        self._search_compact_short = self._search_blob.str.replace(r"\([^)]*\)", "", regex=True).str.replace(
            r"[^0-9a-z\u4e00-\u9fff]+", "", regex=True)
        self._enriched = wide

    def _reference_title(self, ref_id) -> str:
        try:
            entry = self.literature.get(int(ref_id)) or {}
            return str(entry.get("title") or entry.get("reference_short") or "")
        except Exception:
            return ""

    def _enriched_df(self) -> pd.DataFrame:
        self._build()
        return self._enriched

    def filter_options(self) -> dict:
        df = self._enriched_df()
        def uniq(col):
            vals = sorted({str(x) for x in df[col].dropna().unique() if str(x) not in ("", "N.A.", "nan")})
            return vals
        refs = df[["reference_id", "reference_label", "reference_short"]].drop_duplicates("reference_label").copy()
        refs["sort_id"] = pd.to_numeric(refs["reference_id"], errors="coerce").fillna(9999)
        refs = refs.sort_values(["sort_id", "reference_label"])
        ref_options = []
        for _, r in refs.iterrows():
            short = str(r.get("reference_short") or "").strip()
            label = f"{short} ({r['reference_label']})" if short else str(r["reference_label"])
            ref_options.append({"value": str(r["reference_label"]), "label": label})
        return {
            "references": ref_options,
            "ionizable": uniq("ionizable_lipid"),
            "helper": uniq("helper_lipid"),
            "sterol": uniq("sterol"),
            "peg": uniq("peg_lipid"),
            "routes": ["in_vitro", "im", "sc", "iv", "none"],
            "route_options": ROUTE_OPTIONS,
            "target_families": ["expression", "silencing", "functional", "uptake_feature", "none"],
            "target_family_options": TARGET_FAMILY_OPTIONS,
            "arm_types": [{"value": "test", "label": "实验配方"}, {"value": "control", "label": "对照配方"}],
            "sort_groups": [
                {"key": g["key"], "label": g["label"], "options": [dict(o) for o in g["options"]]}
                for g in SORT_GROUPS
            ],
        }

    def sort_groups(self, route: str = "", family: str = "") -> list[dict]:
        """按当前递送途径与读数类型标出可用排序项，供页面联动。"""
        out = []
        for group in SORT_GROUPS:
            options = []
            for opt in group["options"]:
                item = dict(opt)
                item["compatible"] = _sort_option_compatible(opt, route, family)
                options.append(item)
            out.append({"key": group["key"], "label": group["label"], "options": options})
        return out

    def _sort_meta(self, sort: str, order: str) -> dict:
        opt = SORT_OPTION_MAP.get(sort)
        return {
            "field": sort,
            "label": opt["label"] if opt else sort,
            "metric_label": opt["label"].split("（")[0] if opt else sort,
            "order": order,
            "is_efficacy": sort in EFFICACY_SORT_VALUES,
        }

    def _public_row(self, row) -> dict:
        ref_short = str(row.get("reference_short") or "").strip()
        ref_name = re.split(r"\s+\(", ref_short, maxsplit=1)[0].strip()
        return clean_json({
            "formula_id": row["formula_id"],
            "display_name": _formula_display_name(row),
            "reference_id": f"P{int(row['reference_id']):02d}",
            "reference_short": row.get("reference_short", ""),
            "reference_name": ref_name or ref_short,
            "arm_type": row.get("arm_type", "test"),
            "ionizable_lipid": row.get("ionizable_lipid", "N.A."),
            "helper_lipid": row.get("helper_lipid", "N.A."),
            "sterol": row.get("sterol", "N.A."),
            "peg_lipid": row.get("peg_lipid", "N.A."),
            "extra_lipid": row.get("extra_lipid", "N.A."),
            "ionizable_lipid_mol_pct": row.get("ionizable_lipid_mol_pct"),
            "helper_lipid_mol_pct": row.get("helper_lipid_mol_pct"),
            "sterol_mol_pct": row.get("sterol_mol_pct"),
            "peg_lipid_mol_pct": row.get("peg_lipid_mol_pct"),
            "extra_lipid_mol_pct": row.get("extra_lipid_mol_pct"),
            "mol_pct_sum": row.get("mol_pct_sum"),
            "n_rows": int(row.get("n_rows", 0) or 0),
            "route_labels": row.get("route_labels", []),
            "target_families": row.get("target_family_list", []),
            "cell_lines": row.get("cell_lines", []),
            "size_nm": row.get("size_nm"),
            "pdi": row.get("pdi"),
            "ee_pct": row.get("ee_pct"),
            "zeta_potential_mv": row.get("zeta_potential_mv"),
            "size_nm_n": row.get("size_nm_n"),
            "ee_pct_n": row.get("ee_pct_n"),
        })

    def list_formulations(self, filters: dict | None = None) -> dict:
        filters = filters or {}
        df = self._enriched_df()
        notes = []
        mask = pd.Series(True, index=df.index)
        q = str(filters.get("q", "") or "").strip()
        if q:
            terms = [t for t in re.split(r"\s+", q.casefold()) if t]
            for term in terms:
                variants = [term] + SEARCH_ALIASES.get(term, [])
                term_mask = pd.Series(False, index=df.index)
                for variant in variants:
                    if not variant:
                        continue
                    term_mask |= self._search_blob.str.contains(re.escape(variant), regex=True, na=False)
                    compact = _compact_search(variant)
                    if compact:
                        term_mask |= self._search_compact.str.contains(re.escape(compact), regex=True, na=False)
                        term_mask |= self._search_compact_short.str.contains(re.escape(compact), regex=True, na=False)
                mask &= term_mask
        ref = str(filters.get("reference", "") or "").strip()
        if ref:
            label = ref.upper() if ref.upper().startswith("P") else f"P{int(ref):02d}" if ref.isdigit() else ref
            mask &= df["reference_label"] == label
        arm = str(filters.get("arm_type", "") or "").strip()
        if arm in ("test", "control"):
            mask &= df["arm_type"] == arm
        for key, col in [("ionizable", "ionizable_lipid"), ("helper", "helper_lipid"), ("sterol", "sterol"), ("peg", "peg_lipid"), ("extra", "extra_lipid")]:
            val = str(filters.get(key, "") or "").strip()
            if val:
                mask &= df[col].fillna("").astype(str) == val
        route = str(filters.get("route", "") or "").strip()
        if route:
            mask &= df["route_labels"].apply(lambda xs: route in xs)
        fam = str(filters.get("target_family", "") or "").strip()
        if fam:
            mask &= df["target_family_list"].apply(lambda xs: fam in xs)

        sub = df[mask].copy()
        sort = str(filters.get("sort", DEFAULT_SORT) or DEFAULT_SORT)
        route_filter = str(filters.get("route", "") or "").strip()
        family_filter = str(filters.get("target_family", "") or "").strip()
        if sort not in VALID_SORTS:
            notes.append(f"未知排序字段 {sort}，已回退{DEFAULT_SORT}")
            sort = DEFAULT_SORT
        elif sort in EFFICACY_SORT_VALUES and not _sort_option_compatible(
            SORT_OPTION_MAP[sort], route_filter, family_filter
        ):
            notes.append("排序项与当前筛选不匹配，已改为粒径（小→大）")
            sort = DEFAULT_SORT
        order_raw = str(filters.get("order", "") or "").lower()
        if order_raw in ("asc", "desc"):
            order = order_raw
            ascending = order == "asc"
        else:
            order = _SORT_DEFAULT_ORDER.get(sort, "asc")
            ascending = order == "asc"
        sort_col = VALID_SORTS[sort]
        if sort_col not in ("reference_id", "formula_id", "n_rows"):
            sub[sort_col] = pd.to_numeric(sub[sort_col], errors="coerce")
            sub = sub.sort_values(
                [sort_col, "formula_id"], ascending=[ascending, True],
                na_position="last", kind="mergesort",
            )
        else:
            sub = sub.sort_values([sort_col, "formula_id"], ascending=[ascending, True], kind="mergesort")

        total = int(len(sub))
        try:
            page = max(1, int(filters.get("page", 1) or 1))
        except Exception:
            page = 1
        try:
            per_page = int(filters.get("per_page", 5) or 5)
        except Exception:
            per_page = 5
        per_page = max(1, min(100, per_page))
        pages = max(1, math.ceil(total / per_page))
        page = min(page, pages)
        start = (page - 1) * per_page
        page_df = sub.iloc[start:start + per_page]
        sort_meta = self._sort_meta(sort, order)
        items = []
        for _, r in page_df.iterrows():
            item = self._public_row(r)
            if sort_meta["is_efficacy"]:
                val = _as_float(r.get(sort_col))
                item["sort_value"] = val
                item["sort_metric_text"] = _fmt_fold(10.0 ** val) if val is not None else "未报告"
            items.append(item)
        return {
            "items": items,
            "pagination": {"page": page, "per_page": per_page, "total": total, "pages": pages},
            "filters": {k: str(v) for k, v in filters.items() if v not in (None, "")},
            "sort": sort_meta,
            "notes": notes,
        }

    def get_detail(self, formula_id: str) -> dict:
        df = self._enriched_df()
        matches = df[df["formula_id"].astype(str) == str(formula_id)]
        if matches.empty:
            raise LookupError(f"未找到配方：{formula_id}")
        row = matches.iloc[0]
        full = self.data.full()
        meas = full[full["formula_id"].astype(str) == str(formula_id)]
        keep = [c for c in READOUT_FIELDS if c in meas.columns]
        measurements = [clean_json({c: r.get(c) for c in keep}) for _, r in meas.iterrows()]
        lit = self.literature.get(int(row["reference_id"])) or {}
        formula = clean_json({k: row[k] for k in row.index if k not in (
            "formula_id_lower", "route_labels", "cell_lines", "target_family_list", "route_text",
            "cell_lines_text", "reference_label", "reference_title", "route_search_text",
            "payload_search_text") and not str(k).startswith("_sort_")})
        insight = self._formula_insight(row)
        return {
            "formula": formula,
            "display_name": _formula_display_name(row),
            "route_labels": clean_json(row.get("route_labels", [])),
            "route_labels_display": [ROUTE_SHORT_LABELS.get(str(x), str(x)) for x in (row.get("route_labels") or [])],
            "cell_lines": clean_json(row.get("cell_lines", [])),
            "composition": clean_json({k: row.get(k) for k in COMPOSITION_FIELDS if k in row.index}),
            "process": clean_json({k: row.get(k) for k in PROCESS_FIELDS if k in row.index}),
            "physchem": clean_json({
                "size_nm": row.get("size_nm"), "size_nm_n": row.get("size_nm_n"),
                "pdi": row.get("pdi"), "pdi_n": row.get("pdi_n"),
                "ee_pct": row.get("ee_pct"), "ee_pct_n": row.get("ee_pct_n"),
                "zeta_potential_mv": row.get("zeta_potential_mv"), "zeta_potential_mv_n": row.get("zeta_potential_mv_n"),
            }),
            "insight": insight,
            "measurements": measurements,
            "efficacy": _build_efficacy(measurements),
            "measurement_count": int(len(measurements)),
            "literature": clean_json(lit),
        }

    def _formula_insight(self, row) -> dict:
        n_rows = int(row.get("n_rows", 0) or 0)
        n_readouts = int(row.get("n_readout_types", 0) or 0)
        pts = []
        mol_ok = not (row.get("mol_pct_sums_to_100") is not None
                      and str(row.get("mol_pct_sums_to_100")) not in ("1", "1.0", "True", "true"))
        if not mol_ok:
            pts.append("脂质 mol% 合计偏离 100%（已在数据中保留原值，不做静默归一化）。")
        n_conf = 0
        try:
            if row.get("n_conflict_cols") is not None:
                n_conf = max(0, int(float(row.get("n_conflict_cols"))))
        except Exception:
            n_conf = 0
        if n_conf > 0:
            pts.append(f"该配方有 {n_conf} 处数据存在来源冲突，已保留原值。")
        if n_rows > 1:
            pts.append(f"该配方有 {n_rows} 条测量记录；页面展示为汇总值，展开测量记录可查看单条读数。")
        if n_readouts == 0:
            pts.append("该配方没有效力类读数（多为表征或对照）。")
        try:
            mol_sum = f"{float(row.get('mol_pct_sum')):g}%"
        except Exception:
            mol_sum = "—"
        flags = [
            {
                "key": "mol", "icon": "sum", "tone": "ok" if mol_ok else "warn",
                "kicker": "mol% 合计", "value": mol_sum,
                "note": "原值保留" if mol_ok else "偏离 100%，保留原值",
            },
            {
                "key": "rows", "icon": "rows", "tone": "ok",
                "kicker": "测量记录", "value": f"{n_rows} 条",
                "note": f"{n_readouts} 类读数",
            },
            {
                "key": "conflict", "icon": "conflict", "tone": "warn" if n_conf > 0 else "ok",
                "kicker": "来源冲突", "value": f"{n_conf} 处" if n_conf > 0 else "无",
                "note": "已保留原值" if n_conf > 0 else "无需处理",
            },
            {
                "key": "readout", "icon": "readout", "tone": "muted" if n_readouts == 0 else "ok",
                "kicker": "效力读数", "value": "无" if n_readouts == 0 else "有",
                "note": "多为表征或对照" if n_readouts == 0 else "含效力类读数",
            },
        ]
        return {"points": pts, "n_rows": n_rows, "flags": flags}

    def compare(self, ids: list[str]) -> dict:
        ids = [str(x) for x in ids if str(x).strip()]
        if not ids:
            raise ValueError("至少选择一个配方")
        if len(ids) > 3:
            raise ValueError("最多比较 3 个配方")
        details = []
        for fid in ids:
            try:
                details.append(self.get_detail(fid))
            except LookupError:
                raise
        def vals(getter):
            return [getter(d) for d in details]
        fields = []
        sections = [
            ("组成", [
                ("可电离脂质", lambda d: d["composition"].get("ionizable_lipid")),
                ("可电离 mol%", lambda d: d["composition"].get("ionizable_lipid_mol_pct")),
                ("辅助脂质", lambda d: d["composition"].get("helper_lipid")),
                ("辅助 mol%", lambda d: d["composition"].get("helper_lipid_mol_pct")),
                ("甾醇", lambda d: d["composition"].get("sterol")),
                ("甾醇 mol%", lambda d: d["composition"].get("sterol_mol_pct")),
                ("PEG 脂质", lambda d: d["composition"].get("peg_lipid")),
                ("PEG mol%", lambda d: d["composition"].get("peg_lipid_mol_pct")),
                ("额外组分", lambda d: d["composition"].get("extra_lipid")),
                ("mol% 合计", lambda d: d["composition"].get("mol_pct_sum")),
            ]),
            ("工艺与条件", [
                ("N/P 比", lambda d: d["process"].get("np_ratio")),
                ("缓冲 pH", lambda d: d["process"].get("buffer_ph")),
                ("混合方法", lambda d: d["process"].get("mixing_method")),
                ("mRNA 载荷", lambda d: d["process"].get("mrna_payload")),
            ]),
            ("理化汇总", [
                ("粒径 (nm)", lambda d: d["physchem"].get("size_nm")),
                ("PDI", lambda d: d["physchem"].get("pdi")),
                ("包封率 (%)", lambda d: d["physchem"].get("ee_pct")),
                ("Zeta 电位 (mV)", lambda d: d["physchem"].get("zeta_potential_mv")),
                ("测量记录数", lambda d: d["measurement_count"]),
                ("文献", lambda d: d["formula"]["reference_short"]),
            ]),
        ]
        for section, rows in sections:
            for label, getter in rows:
                values = vals(getter)
                fields.append({
                    "section": section, "label": label, "values": values,
                    "different": len({str(v) for v in values}) > 1,
                })
        return {
            "formulas": [clean_json({
                "formula_id": d["formula"]["formula_id"],
                "display_name": d.get("display_name") or _formula_display_name(d["formula"]),
                "reference_id": (d.get("literature") or {}).get("reference_id") or (
                    f"P{int(d['formula']['reference_id']):02d}" if str(d["formula"].get("reference_id", "")).strip().isdigit() else d["formula"].get("reference_id")),
                "reference_short": d["formula"]["reference_short"],
                "arm_type": d["formula"].get("arm_type"),
            }) for d in details],
            "fields": fields,
            "warning": "比较只展示文献报告值；跨文献的粒径/包封率/Zeta 测量方法与条件不同，不可据此断言某个配方更优。",
        }

    def combinations(self, q: str = "") -> dict:
        df = self._enriched_df()
        q = str(q or "").strip().casefold()
        groups = {}
        for _, row in df.iterrows():
            key = (row.get("ionizable_lipid"), row.get("helper_lipid"), row.get("peg_lipid"))
            g = groups.setdefault(key, {"n_formulas": 0, "references": set(), "example": row["formula_id"], "sterols": set()})
            g["n_formulas"] += 1
            g["references"].add(f"P{int(row['reference_id']):02d}")
            g["sterols"].add(row.get("sterol"))
        items = []
        for (ion, helper, peg), g in groups.items():
            blob = f"{ion} {helper} {peg}".casefold()
            if q and q not in blob:
                continue
            items.append({
                "ionizable_lipid": ion, "helper_lipid": helper, "peg_lipid": peg,
                "n_formulas": int(g["n_formulas"]), "n_references": len(g["references"]),
                "references": sorted(g["references"]),
                "sterols": sorted(str(x) for x in g["sterols"] if x not in (None, "N.A.", "")),
                "example_formula_id": g["example"],
            })
        items.sort(key=lambda x: (-x["n_formulas"], str(x["ionizable_lipid"])))
        return {"total": len(items), "items": items}