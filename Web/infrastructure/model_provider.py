# -*- coding: utf-8 -*-
"""版本化模型产物加载、推理、适用域与敏感性诊断。

模型文件只读；加载前校验 SHA-256。适用域的距离计算直接复用
`机器学习/core/screening.py` 的 `DomainChecker`，不重写科研公式。
"""
from __future__ import annotations

import hashlib
import math
import sys
import threading
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from .artifacts import ArtifactProvider


class ArtifactIntegrityError(RuntimeError):
    pass


class ModelUnavailableError(RuntimeError):
    pass


_BUNDLE_CACHE: dict[tuple[str, str, str], dict] = {}
_BUNDLE_LOCK = threading.RLock()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _clean_number(v):
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        v = float(v)
        return None if (math.isnan(v) or math.isinf(v)) else v
    return v


class ModelProvider:
    def __init__(self, artifacts: ArtifactProvider, ml_dir: Path, limits: dict | None = None):
        self.artifacts = artifacts
        self.ml_dir = Path(ml_dir)
        self.limits = limits or {}
        if str(self.ml_dir) not in sys.path:
            sys.path.insert(0, str(self.ml_dir))

    # ------------------------------------------------------------------
    # 加载与校验
    # ------------------------------------------------------------------
    def _load_bundle(self, target_key: str, version: str = "v1") -> dict:
        key = (str(self.artifacts.web_root), target_key, version)
        with _BUNDLE_LOCK:
            if key in _BUNDLE_CACHE:
                return _BUNDLE_CACHE[key]
        try:
            meta = self.artifacts.model_meta(target_key, version)
            vdir = self.artifacts.model_version_dir(target_key, version)
            model_path = vdir / "model.joblib"
            if not model_path.exists():
                raise ModelUnavailableError(f"模型文件缺失（{target_key} {version}）")
            actual_sha = _sha256_file(model_path)
            expected_sha = meta.get("artifact", {}).get("sha256")
            if expected_sha and actual_sha != expected_sha:
                raise ArtifactIntegrityError(
                    f"模型产物哈希不匹配（{target_key} {version}）：期望 {expected_sha[:12]}…，实际 {actual_sha[:12]}…"
                )
            try:
                obj = joblib.load(model_path)
            except Exception as e:  # 不把内部路径/堆栈暴露到 API
                raise ModelUnavailableError(f"模型产物无法加载（{target_key} {version}）：{type(e).__name__}") from e
            if not isinstance(obj, dict) or "pipeline" not in obj or "columns" not in obj:
                raise ModelUnavailableError(f"模型产物结构不完整（{target_key} {version}）")
            bundle = {
                "target_key": target_key,
                "version": version,
                "meta": meta,
                "pipeline": obj["pipeline"],
                "columns": list(obj["columns"]),
                "defaults": dict(obj.get("defaults", {})),
                "preprocessing": self.artifacts.preprocessing(target_key, version),
                "domain_state": self.artifacts.domain(target_key, version),
                "ranges": self.artifacts.ranges(target_key, version),
                "lipid_support": self.artifacts.lipid_support(target_key, version),
                "sensitivity_protocol": self.artifacts.sensitivity_protocol(target_key, version),
                "model_path": str(model_path),
                "sha256": actual_sha,
            }
        except (ArtifactIntegrityError, ModelUnavailableError):
            raise
        except FileNotFoundError as e:
            raise ModelUnavailableError(f"模型配套产物缺失（{target_key} {version}）") from e
        except Exception as e:
            raise ModelUnavailableError(f"模型产物加载失败（{target_key} {version}）：{type(e).__name__}") from e
        with _BUNDLE_LOCK:
            _BUNDLE_CACHE[key] = bundle
        return bundle

    def available_targets(self) -> list[str]:
        out = []
        for t in self.artifacts.targets():
            if t.get("model_id") and t.get("readiness") in ("Ready", "Limited"):
                out.append(t["target_key"])
        return out

    def verify_all(self) -> dict:
        result = {"ok": True, "models": {}, "errors": []}
        for entry in self.artifacts.model_registry.get("models", []):
            target = entry["target_key"]
            try:
                bundle = self._load_bundle(target, entry.get("version", "v1"))
                result["models"][target] = {
                    "ok": True, "model_id": bundle["meta"]["model_id"],
                    "version": bundle["version"], "sha256": bundle["sha256"][:16],
                    "status": bundle["meta"]["status"],
                }
            except Exception as e:
                result["ok"] = False
                result["errors"].append({"target_key": target, "error": f"{type(e).__name__}: {e}"})
                result["models"][target] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        return result

    def get_bundle(self, target_key: str) -> dict:
        entry = self.artifacts.model_for_target(target_key)
        if not entry:
            raise ModelUnavailableError(f"目标 {target_key} 当前没有可用模型产物")
        return self._load_bundle(target_key, entry.get("version", "v1"))

    def public_model_info(self, target_key: str) -> dict:
        bundle = self.get_bundle(target_key)
        meta = bundle["meta"]
        return {
            "model_id": meta["model_id"],
            "version": meta["version"],
            "status": meta["status"],
            "readiness": meta["readiness"],
            "readiness_reason": meta["readiness_reason"],
            "algorithm": meta["algorithm"],
            "artifact_sha256": meta["artifact"]["sha256"],
            "training_data": meta["training_data"],
            "limitations": meta["limitations"],
        }

    # ------------------------------------------------------------------
    # 特征补齐与预测
    # ------------------------------------------------------------------
    @staticmethod
    def _is_missing(v) -> bool:
        if v is None:
            return True
        if isinstance(v, float) and math.isnan(v):
            return True
        if isinstance(v, str):
            s = v.strip()
            return s == "" or s.upper() == "N.A."
        return False

    def prepare_features(self, bundle: dict, supplied: dict) -> dict:
        cols = bundle["columns"]
        pre = bundle["preprocessing"]
        num_cols = set(pre.get("numeric_columns", []))
        defaults = bundle["defaults"]
        # D44：包封率模型使用语义粗分类，从用户输入的原始自由文本推导；
        # D68：配方级 ML 表模型需要比例/类别等派生特征；其余目标模型不含这些列，推导无副作用。
        from core.ml_features import derive_ml_features
        from core.feature_cleaning import CLEAN_CATEGORICAL, derive_clean_categories
        user_supplied_keys = set(supplied.keys())
        supplied = derive_ml_features(supplied)
        if any(c in cols for c in CLEAN_CATEGORICAL):
            supplied = derive_clean_categories(supplied)
        row: dict[str, Any] = {}
        filled = []
        unused = []
        supplied_clean = {}
        for k, v in supplied.items():
            if not self._is_missing(v):
                supplied_clean[k] = v
        for c in cols:
            if c in supplied_clean:
                v = supplied_clean[c]
                if c in num_cols:
                    try:
                        v = float(v)
                    except (TypeError, ValueError) as e:
                        raise ValueError(f"字段 {c} 必须是数值") from e
                    if not math.isfinite(v):
                        raise ValueError(f"字段 {c} 必须是有限数值")
                else:
                    v = str(v)
                row[c] = v
            else:
                d = defaults.get(c, pre.get("categorical_impute", {}).get(c) if c not in num_cols else pre.get("numeric_impute", {}).get(c))
                if self._is_missing(d):
                    d = 0.0 if c in num_cols else "N.A."
                if c in num_cols:
                    d = float(d)
                else:
                    d = str(d)
                row[c] = d
                filled.append({
                    "field": c,
                    "value": _clean_number(d),
                    "source": "training_median" if c in num_cols else "training_mode",
                })
        for k, v in supplied_clean.items():
            if k not in cols and k in user_supplied_keys:
                unused.append(k)
        return {
            "row": row,
            "filled": filled,
            "unused": unused,
            "supplied_clean": supplied_clean,
        }

    def _frame(self, bundle: dict, rows: list[dict]) -> pd.DataFrame:
        return pd.DataFrame([{c: r[c] for c in bundle["columns"]} for r in rows], columns=bundle["columns"])

    def predict_row(self, bundle: dict, row: dict) -> float:
        df = self._frame(bundle, [row])
        return float(bundle["pipeline"].predict(df)[0])

    def predict_batch(self, bundle: dict, rows: list[dict]) -> np.ndarray:
        if not rows:
            return np.array([], dtype=float)
        return np.asarray(bundle["pipeline"].predict(self._frame(bundle, rows)), dtype=float)

    # ------------------------------------------------------------------
    # 适用域
    # ------------------------------------------------------------------
    def _checker(self, state: dict):
        from core.screening import DomainChecker
        if not state.get("available"):
            return None
        checker = object.__new__(DomainChecker)
        checker.numeric = list(state["numeric_features"])
        checker.quantile = float(state.get("quantile", 0.95))
        checker.mean_ = np.asarray(state["mean"], dtype=float)
        checker.prec_ = np.asarray(state["precision"], dtype=float)
        checker.medians_ = dict(state.get("medians", {}))
        max_d = state.get("max_training_distance")
        checker.max_d_ = float(max_d) if max_d is not None else float("nan")
        checker.train_d_ = None
        return checker

    def domain_status_from_distance(self, state: dict, distance: float) -> str:
        th = state.get("thresholds", {})
        inner = th.get("in_domain_max")
        borderline = th.get("borderline_max")
        if distance is None or not np.isfinite(distance):
            return "unknown"
        if inner is not None and distance <= float(inner):
            return "in_domain"
        if borderline is not None and distance <= float(borderline):
            return "borderline"
        return "out_of_domain"

    def domain_assessment(self, bundle: dict, row: dict) -> dict:
        state = bundle["domain_state"]
        checker = self._checker(state)
        df = self._frame(bundle, [row])
        distance = float(checker.distances(df)[0]) if checker is not None else float("nan")
        status = self.domain_status_from_distance(state, distance)

        # 关键单变量支持
        univariate = []
        ranges = bundle["ranges"]
        for field, r in ranges.items():
            if field not in row:
                continue
            try:
                v = float(row[field])
            except (TypeError, ValueError):
                continue
            if not np.isfinite(v):
                continue
            if v < r["min"] or v > r["max"]:
                s = "outside_observed_range"
            elif v < r["p05"] or v > r["p95"]:
                s = "sparse_edge"
            else:
                s = "within_p05_p95"
            univariate.append({
                "field": field, "value": round(v, 6), "min": round(r["min"], 6),
                "p05": round(r["p05"], 6), "p95": round(r["p95"], 6),
                "max": round(r["max"], 6), "status": s,
            })

        # 脂质身份与组合支持
        support = bundle["lipid_support"]
        identity_counts = support.get("identity_counts", {})
        flags = []
        identities = {}
        for slot in ["ionizable_lipid", "helper_lipid", "sterol", "peg_lipid", "extra_lipid"]:
            val = row.get(slot)
            if self._is_missing(val):
                continue
            val = str(val)
            identities[slot] = val
            if slot in identity_counts:
                if val not in identity_counts[slot]:
                    flags.append({
                        "code": "unseen_lipid_identity",
                        "field": slot,
                        "value": val,
                        "message": f"{slot} 身份“{val}”未出现在该目标训练数据中，模型对该特征按未知类别处理。",
                    })
        if all(s in identities for s in ["ionizable_lipid", "helper_lipid", "sterol", "peg_lipid"]):
            combo = " | ".join(identities[s] for s in ["ionizable_lipid", "helper_lipid", "sterol", "peg_lipid"])
            if combo not in set(c["combo"] for c in support.get("observed_combinations", [])):
                flags.append({
                    "code": "unseen_lipid_combination",
                    "value": combo,
                    "message": "这四个脂质身份的组合未出现在该目标训练数据中；模型可能产生不可靠外推。",
                })
        # 单变量越界也汇总到 flags（不改变 distance 状态）
        out_of_range = [u["field"] for u in univariate if u["status"] == "outside_observed_range"]
        if out_of_range:
            flags.append({
                "code": "univariate_out_of_range",
                "fields": out_of_range,
                "message": "部分关键数值超出训练集观测范围：" + ", ".join(out_of_range),
            })

        return {
            "status": status,
            "distance": None if not np.isfinite(distance) else round(distance, 6),
            "thresholds": state.get("thresholds", {}),
            "ad_config_version": state.get("ad_config_version"),
            "rule": state.get("three_state_rule"),
            "univariate_support": univariate,
            "flags": flags,
            "availability": "available" if checker is not None else "unavailable",
        }

    # ------------------------------------------------------------------
    # 敏感性诊断（不是预测区间）
    # ------------------------------------------------------------------
    def sensitivity(self, bundle: dict, row: dict, base_pred: float, supplied: dict) -> dict:
        protocol = bundle["sensitivity_protocol"]
        pre = bundle["preprocessing"]
        num_cols = set(pre.get("numeric_columns", []))
        ranges = bundle["ranges"]
        fields = [f for f in protocol.get("fields", []) if f in bundle["columns"] and f in num_cols]
        factor = float(protocol.get("relative_perturbation", 0.10))
        thresholds = protocol.get("stability_status_thresholds", {})
        med_thr = float(thresholds.get("spread_over_target_iqr_medium", 0.25))
        high_thr = float(thresholds.get("spread_over_target_iqr_high", 0.50))
        target_iqr = float(bundle["meta"]["target_summary"]["iqr"])
        supplied_clean = {
            k: v for k, v in (supplied or {}).items()
            if not self._is_missing(v) and k in bundle["columns"]
        }
        rows = []
        meta_fields = []
        for f in fields:
            v0 = float(row[f])
            if f in supplied_clean:
                try:
                    v = float(supplied_clean[f])
                except (TypeError, ValueError):
                    v = v0
                if abs(v) > 1e-9:
                    lo, hi = v * (1 - factor), v * (1 + factor)
                elif f in ranges:
                    lo, hi = float(ranges[f]["p05"]), float(ranges[f]["p95"])
                else:
                    continue
            else:
                if f in ranges:
                    lo, hi = float(ranges[f]["p05"]), float(ranges[f]["p95"])
                elif abs(v0) > 1e-9:
                    lo, hi = v0 * (1 - factor), v0 * (1 + factor)
                else:
                    continue
            if "mol_pct" in f:
                lo = max(0.0, lo)
                hi = max(0.0, hi)
            if f == "buffer_ph":
                lo, hi = max(0.0, min(14.0, lo)), max(0.0, min(14.0, hi))
            if abs(hi - lo) < 1e-12:
                continue
            row_lo, row_hi = dict(row), dict(row)
            row_lo[f], row_hi[f] = lo, hi
            rows.extend([row_lo, row_hi])
            meta_fields.append({"field": f, "low": lo, "high": hi, "supplied": f in supplied_clean})
        if not rows:
            return {
                "protocol_version": protocol.get("protocol_version"),
                "status": "unavailable",
                "max_normalized_spread": None,
                "summary": "无可扰动字段或训练分布无变化范围",
                "fields": [],
                "interpretation": protocol.get("interpretation"),
            }
        preds = self.predict_batch(bundle, rows)
        entries = []
        denom = max(target_iqr, 1e-12)
        for i, mf in enumerate(meta_fields):
            lo_p = float(preds[2 * i])
            hi_p = float(preds[2 * i + 1])
            spread = abs(hi_p - lo_p)
            normalized = spread / denom
            if normalized >= high_thr:
                level = "high"
            elif normalized >= med_thr:
                level = "medium"
            else:
                level = "low"
            entries.append({
                "field": mf["field"],
                "low": round(mf["low"], 6),
                "high": round(mf["high"], 6),
                "supplied": mf["supplied"],
                "prediction_low": round(lo_p, 6),
                "prediction_high": round(hi_p, 6),
                "spread": round(spread, 6),
                "normalized_spread": round(normalized, 6),
                "level": level,
            })
        entries.sort(key=lambda x: x["normalized_spread"], reverse=True)
        max_norm = entries[0]["normalized_spread"]
        if max_norm >= high_thr:
            overall = "high"
        elif max_norm >= med_thr:
            overall = "medium"
        else:
            overall = "low"
        return {
            "protocol_version": protocol.get("protocol_version"),
            "status": overall,
            "max_normalized_spread": max_norm,
            "thresholds": {"medium": med_thr, "high": high_thr},
            "summary": f"最大预测变化幅度为训练目标 IQR 的 {max_norm:.2f} 倍（仅表示输入敏感性，不是置信区间）",
            "fields": entries,
            "interpretation": protocol.get("interpretation"),
        }

    # ------------------------------------------------------------------
    # 对外主入口
    # ------------------------------------------------------------------
    def predict_target(self, target_key: str, supplied: dict, with_sensitivity: bool = True) -> dict:
        bundle = self.get_bundle(target_key)
        prep = self.prepare_features(bundle, supplied)
        row = prep["row"]
        base = self.predict_row(bundle, row)
        domain = self.domain_assessment(bundle, row)
        sensitivity = self.sensitivity(bundle, row, base, prep["supplied_clean"]) if with_sensitivity else None
        meta = bundle["meta"]
        target = self.artifacts.target(target_key) or {}
        warnings = list(meta.get("warnings", []))
        if meta.get("readiness") != "Ready":
            warnings.append(meta.get("readiness_reason", "模型处于 Limited 状态"))
        for f in domain["flags"]:
            if f["code"] in ("unseen_lipid_identity", "unseen_lipid_combination"):
                warnings.append(f["message"])
        return {
            "target_key": target_key,
            "label": target.get("label", meta.get("target_key")),
            "short": target.get("short"),
            "unit": target.get("unit"),
            "direction": target.get("direction"),
            "value": base,
            "readiness": meta.get("readiness"),
            "readiness_reason": meta.get("readiness_reason"),
            "model": {
                "model_id": meta["model_id"],
                "version": meta["version"],
                "algorithm": meta["algorithm"],
                "status": meta["status"],
                "artifact_sha256": meta["artifact"]["sha256"],
                "feature_group": meta["feature_group"],
                "feature_schema_version": meta["feature_schema_version"],
            },
            "historical_performance": {
                "cv": meta["metrics"].get("cv", {}),
                "r2": meta["metrics"].get("r2"),
                "rmse": meta["metrics"].get("rmse"),
                "mae": meta["metrics"].get("mae"),
                "n": meta["metrics"].get("n"),
                "per_fold": meta["metrics"].get("per_fold", []),
            },
            "data_support": {
                "n_rows": meta["training_data"]["n_rows"],
                "n_papers": meta["training_data"]["n_papers"],
                "dataset_version": meta["training_data"]["dataset_version"],
                "target_summary": meta["target_summary"],
                "unseen_lipid_flags": [f for f in domain["flags"] if f["code"].startswith("unseen_lipid")],
            },
            "input_completeness": {
                "model_feature_count": len(bundle["columns"]),
                "supplied_model_fields": len(prep["supplied_clean"]),
                "auto_filled_count": len(prep["filled"]),
                "auto_filled": prep["filled"],
                "unused_fields": prep["unused"],
            },
            "stability": sensitivity,
            "domain": domain,
            "warnings": warnings,
        }


    # ------------------------------------------------------------------
    # 效力研究性估计（独立产物，不进入正式目标/模型注册表）
    # ------------------------------------------------------------------
    def exploratory_registry(self) -> dict:
        path = self.artifacts.web_root / "artifacts" / "exploratory" / "registry.json"
        if not path.exists():
            return {"targets": []}
        try:
            import json
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {"targets": []}

    def _load_exploratory_bundle(self, entry: dict) -> dict:
        import json
        vdir = self.artifacts.web_root / entry["path"]
        model_path = vdir / "model.joblib"
        meta = json.loads((vdir / "model_meta.json").read_text(encoding="utf-8"))
        cache_key = ("exploratory", str(model_path), entry.get("sha256", ""))
        with _BUNDLE_LOCK:
            if cache_key in _BUNDLE_CACHE:
                return _BUNDLE_CACHE[cache_key]
        if not model_path.exists():
            raise ModelUnavailableError(f"效力研究性模型缺失（{entry.get('target_key')}）")
        actual_sha = _sha256_file(model_path)
        expected_sha = entry.get("sha256") or meta.get("artifact", {}).get("sha256")
        if expected_sha and actual_sha != expected_sha:
            raise ArtifactIntegrityError(
                f"效力研究性模型哈希不匹配（{entry.get('target_key')}）：校验失败"
            )
        obj = joblib.load(model_path)
        preprocessing = json.loads((vdir / "preprocessing.json").read_text(encoding="utf-8"))
        bundle = {
            "target_key": entry["target_key"],
            "version": entry.get("version", "v1"),
            "meta": meta,
            "pipeline": obj["pipeline"],
            "columns": list(obj["columns"]),
            "defaults": dict(obj.get("defaults") or preprocessing.get("defaults") or {}),
            "preprocessing": preprocessing,
        }
        with _BUNDLE_LOCK:
            _BUNDLE_CACHE[cache_key] = bundle
        return bundle

    _EXPLORATORY_PHYS_MAP = {
        "phys:size_nm": "oof_pred_size_nm",
        "phys:pdi": "oof_pred_pdi",
        "phys:ee_pct": "oof_pred_ee_pct",
        "phys:zeta_potential_mv": "oof_pred_zeta_potential_mv",
    }

    def warm_exploratory(self) -> dict:
        """后台预热效力研究性估计模型；单个失败不阻断正式模型。"""
        ok, errors = True, []
        for entry in self.exploratory_registry().get("targets", []):
            if not entry.get("available"):
                continue
            try:
                self._load_exploratory_bundle(entry)
            except Exception as e:
                ok = False
                errors.append(f"{entry.get('target_key')}: {type(e).__name__}: {e}")
        return {"ok": ok, "errors": errors}

    def predict_exploratory_efficacy(self, supplied: dict, phys_values: dict | None = None) -> list[dict]:
        """返回 6 个效力目标的研究性估计（含未训练目标的说明）。"""
        reg = self.exploratory_registry()
        out = []
        phys_values = phys_values or {}
        for entry in reg.get("targets", []):
            base = {
                "target_key": entry.get("target_key"),
                "label": entry.get("label"),
                "short": entry.get("short"),
                "unit": entry.get("unit"),
                "uses_phys_context": bool(entry.get("uses_phys_context")),
                "research_note": "研究性估计：未达可靠预测标准，仅供参考，不参与正式预测与决策。",
            }
            if not entry.get("available"):
                out.append({**base, "available": False, "reason": entry.get("reason", "数据不足，未训练")})
                continue
            try:
                bundle = self._load_exploratory_bundle(entry)
                merged = dict(supplied or {})
                if entry.get("uses_phys_context"):
                    for tk, col in self._EXPLORATORY_PHYS_MAP.items():
                        v = phys_values.get(tk)
                        if v is not None and math.isfinite(float(v)):
                            merged[col] = float(v)
                prep = self.prepare_features(bundle, merged)
                value = self.predict_row(bundle, prep["row"])
                m = entry.get("metrics") or {}
                out.append({
                    **base, "available": True, "value": float(value),
                    "model": {
                        "model_id": entry.get("model_id"),
                        "version": entry.get("version"),
                        "algorithm": entry.get("algorithm"),
                        "algorithm_name": entry.get("algorithm_name"),
                    },
                    "metrics": {
                        "r2": m.get("r2"), "rmse": m.get("rmse"), "mae": m.get("mae"),
                        "n": m.get("n", entry.get("n")),
                    },
                    "n_papers": entry.get("n_papers"),
                    "warnings": entry.get("warnings") or [],
                })
            except Exception as e:
                out.append({**base, "available": False,
                            "reason": f"研究性估计暂不可用（{type(e).__name__}）"})
        return out

    def predict_exploratory_candidates(self, target_key: str, candidates: list[dict],
                                       phys_predictions: list[dict] | None = None) -> dict:
        """供 Screening 按单个效力研究性目标批量排序使用（不改正式 registry/readiness）。"""
        reg = self.exploratory_registry()
        entry = next((x for x in reg.get("targets", []) if x.get("target_key") == target_key), None)
        if entry is None:
            raise ModelUnavailableError(f"未找到效力研究性目标：{target_key}")
        if not entry.get("available"):
            raise ModelUnavailableError(entry.get("reason") or f"效力研究性目标不可用：{target_key}")
        bundle = self._load_exploratory_bundle(entry)
        prep_rows = []
        filled_union = set()
        for i, cand in enumerate(candidates):
            merged = dict(cand or {})
            if entry.get("uses_phys_context") and phys_predictions:
                pd = phys_predictions[i] or {}
                for tk, col in self._EXPLORATORY_PHYS_MAP.items():
                    v = pd.get(tk)
                    if v is not None and math.isfinite(float(v)):
                        merged[col] = float(v)
            prep = self.prepare_features(bundle, merged)
            prep_rows.append(prep)
            filled_union.update(f["field"] for f in prep["filled"])
        rows = [p["row"] for p in prep_rows]
        preds = self.predict_batch(bundle, rows)
        m = entry.get("metrics") or {}
        return {
            "target_key": target_key,
            "label": entry.get("label") or target_key,
            "short": entry.get("short") or entry.get("label") or target_key,
            "unit": entry.get("unit"),
            "uses_phys_context": bool(entry.get("uses_phys_context")),
            "values": [float(x) for x in preds],
            "model": {
                "model_id": entry.get("model_id"),
                "version": entry.get("version"),
                "algorithm": entry.get("algorithm"),
                "algorithm_name": entry.get("algorithm_name"),
            },
            "metrics": {
                "r2": m.get("r2"), "rmse": m.get("rmse"), "mae": m.get("mae"),
                "n": m.get("n", entry.get("n")),
            },
            "n_papers": entry.get("n_papers"),
            "warnings": entry.get("warnings") or [],
            "auto_filled_fields": sorted(filled_union),
        }

    def predict_all(self, supplied: dict) -> list[dict]:
        out = []
        for entry in self.artifacts.model_registry.get("models", []):
            out.append(self.predict_target(entry["target_key"], supplied))
        return out

    def predict_candidates(self, candidates: list[dict]) -> dict:
        """供 Screening 使用：对候选行批量推理四项理化目标并计算域状态。"""
        if not candidates:
            return {"targets": {}, "candidate_count": 0}
        per_target = {}
        for entry in self.artifacts.model_registry.get("models", []):
            target_key = entry["target_key"]
            bundle = self.get_bundle(target_key)
            prep_rows = []
            filled_union = set()
            for cand in candidates:
                prep = self.prepare_features(bundle, cand)
                prep_rows.append(prep)
                filled_union.update(f["field"] for f in prep["filled"])
            rows = [p["row"] for p in prep_rows]
            preds = self.predict_batch(bundle, rows)
            state = bundle["domain_state"]
            checker = self._checker(state)
            dists = checker.distances(self._frame(bundle, rows)) if checker is not None else np.full(len(rows), np.nan)
            statuses = [self.domain_status_from_distance(state, float(d)) for d in dists]
            per_target[target_key] = {
                "model_id": bundle["meta"]["model_id"],
                "version": bundle["meta"]["version"],
                "status": bundle["meta"]["status"],
                "predictions": [float(p) for p in preds],
                "distances": [None if not np.isfinite(d) else round(float(d), 6) for d in dists],
                "domain_statuses": statuses,
                "auto_filled_fields": sorted(filled_union),
            }
        return {"targets": per_target, "candidate_count": len(candidates)}