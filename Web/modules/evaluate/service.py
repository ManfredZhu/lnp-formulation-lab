# -*- coding: utf-8 -*-
"""Evaluate 模块业务逻辑：输入规范化、预览、预测与 A/B 配方比较。"""
from __future__ import annotations

import math
from copy import deepcopy

from modules.registries.lipid import SLOT_CLASS, SLOT_FIELDS
from schemas.formulation import (
    CATEGORICAL_FIELDS, DESCRIPTOR_FIELDS, GROUP_KEYS, INTEGER_FIELDS,
    MOL_FIELDS, NUMERIC_RULES, PROCESS_FIELDS,
)
from schemas.prediction_record import build_prediction_record

# A/B 比较的逻辑字段归并：额外组分名称与 mol% 成对展示为同一个变量
EXTRA_COMPONENT_FIELDS = ("extra_lipid", "extra_lipid_mol_pct")
BASE_LIPID_NAME_FIELDS = ("ionizable_lipid", "helper_lipid", "sterol", "peg_lipid")
BASE_LIPID_MOL_FIELDS = (
    "ionizable_lipid_mol_pct", "helper_lipid_mol_pct",
    "sterol_mol_pct", "peg_lipid_mol_pct",
)


class ValidationErrorPayload(ValueError):
    def __init__(self, errors: list[dict], preview: dict | None = None):
        super().__init__("输入校验未通过")
        self.errors = errors
        self.preview = preview


class EvaluateService:
    def __init__(self, app_config, artifacts, target_registry, lipid_registry, model_provider):
        self.config = app_config
        self.artifacts = artifacts
        self.targets = target_registry
        self.lipids = lipid_registry
        self.models = model_provider
        self.limits = app_config.limits()
        self.allowed_fields = set()
        for t in target_registry.list():
            for f in t.get("input_fields", []):
                self.allowed_fields.add(f["name"])

    # ------------------------------------------------------------------
    # 输入展开与校验
    # ------------------------------------------------------------------
    def _flatten(self, payload: dict, errors: list[dict]) -> dict:
        if not isinstance(payload, dict):
            errors.append({"field": "_input", "message": "输入必须是 JSON 对象"})
            return {}
        flat = {}
        for k, v in payload.items():
            if k in GROUP_KEYS:
                if not isinstance(v, dict):
                    errors.append({"field": k, "message": f"{k} 必须为对象"})
                    continue
                for fk, fv in v.items():
                    if fk in flat:
                        errors.append({"field": fk, "message": f"字段 {fk} 重复出现"})
                    flat[fk] = fv
            else:
                if k in flat:
                    errors.append({"field": k, "message": f"字段 {k} 重复出现"})
                flat[k] = v
        for k in flat:
            if k not in self.allowed_fields:
                errors.append({"field": k, "message": f"未知字段：{k}（Web 仅接受 B 组设计期输入字段）"})
        return flat

    def _clean_str(self, v) -> str | None:
        if v is None:
            return None
        s = str(v).strip()
        return s or None

    def validate_and_preview(self, payload: dict) -> dict:
        errors: list[dict] = []
        warnings: list[dict] = []
        flat = self._flatten(payload, errors)
        # 额外组分选择“不添加”（名称为空）时，其 mol% 一律视为无效输入忽略，不报评估失败
        if self._clean_str(flat.get("extra_lipid")) is None:
            flat.pop("extra_lipid_mol_pct", None)
        normalized: dict = {}
        resolved: dict = {}

        # 1) 基础类型解析
        for k, v in flat.items():
            if k not in self.allowed_fields:
                continue
            if k == "extra_lipid" or k == "extra_lipid_mol_pct":
                pass
            if k in NUMERIC_RULES:
                if v is None or (isinstance(v, str) and v.strip() == ""):
                    continue
                if isinstance(v, bool):
                    errors.append({"field": k, "message": f"{k} 必须是数值，不能是布尔值"})
                    continue
                try:
                    num = float(v)
                except (TypeError, ValueError):
                    errors.append({"field": k, "message": f"{k} 必须是数值"})
                    continue
                if not math.isfinite(num):
                    errors.append({"field": k, "message": f"{k} 必须是有限数值"})
                    continue
                lo, hi = NUMERIC_RULES[k]
                if num < lo or num > hi:
                    errors.append({"field": k, "message": f"{k}={num} 超出允许范围 [{lo}, {hi}]"})
                    continue
                if k in INTEGER_FIELDS and abs(num - round(num)) > 1e-9:
                    errors.append({"field": k, "message": f"{k} 必须为整数"})
                    continue
                if k in MOL_FIELDS and num <= 0:
                    errors.append({"field": k, "message": f"{k} 必须大于 0（不使用的组分请留空）"})
                    continue
                normalized[k] = num
            elif k in CATEGORICAL_FIELDS:
                s = self._clean_str(v)
                if s is not None:
                    if len(s) > 200:
                        errors.append({"field": k, "message": f"{k} 文本过长（上限 200 字符）"})
                        continue
                    normalized[k] = s

        # 2) 脂质身份解析与槽位完整性
        slot_zh = {"ionizable": "可电离脂质", "helper": "辅助脂质", "sterol": "甾醇",
                   "peg": "PEG 脂质", "extra": "额外组分"}
        component_rows = []
        active_slots = []
        for slot in ["ionizable", "helper", "sterol", "peg", "extra"]:
            name_field, pct_field = SLOT_FIELDS[slot]
            zh = slot_zh[slot]
            name_raw = normalized.get(name_field)
            pct = normalized.get(pct_field)
            if slot == "extra" and name_raw is None and pct is None:
                continue
            if name_raw is None and pct is None:
                continue
            if name_raw is None and pct is not None:
                errors.append({"field": name_field, "message": f"填写了“{zh} mol%”但未选择{zh}；请选择脂质，或清空该 mol%。"})
                continue
            if name_raw is not None and pct is None:
                errors.append({"field": pct_field, "message": f"已选择{zh}“{name_raw}”，但未填写“{zh} mol%”；请补填 mol%，并调整其他组分使合计为 100 ± 5%。"})
                continue
            res = self.lipids.resolve(name_raw, SLOT_CLASS[slot])
            resolved[slot] = res
            if not res["known"]:
                errors.append({"field": name_field, "message": res["reason"]})
                continue
            if not res["class_ok"]:
                errors.append({"field": name_field, "message": res["reason"]})
                continue
            canonical = res["canonical_name"]
            if canonical != name_raw:
                warnings.append({
                    "field": name_field,
                    "code": "LIPID_ALIAS_NORMALIZED",
                    "message": f"{slot} 脂质“{name_raw}”已解析为注册表名称“{canonical}”。",
                })
            normalized[name_field] = canonical
            active_slots.append(slot)
            component_rows.append({
                "slot": slot, "class": SLOT_CLASS[slot], "field": name_field,
                "pct_field": pct_field, "name": canonical, "raw_name": name_raw,
                "mol_pct": pct, "lipid_id": res.get("lipid_id"),
            })

        if "ionizable" not in resolved or not resolved.get("ionizable", {}).get("known") or not resolved.get("ionizable", {}).get("class_ok"):
            errors.append({"field": "ionizable_lipid", "message": "可电离脂质是必填项，且必须来自 Ionizable 注册表"})
        if len(active_slots) < 3:
            errors.append({"field": "composition", "message": "至少需要提供三个脂质组分（含可电离脂质）；四脂质配方可留空第五项"})

        # 3) 组成总和校验（仅当没有身份错误时避免误导）
        comp_sum = round(sum(float(c["mol_pct"]) for c in component_rows), 6) if component_rows else 0.0
        tolerance = float(self.limits.get("composition_tolerance_pct", 5.0))
        sum_ok = 95.0 <= comp_sum <= 105.0 and abs(comp_sum - 100.0) <= tolerance + 1e-9
        if component_rows and not sum_ok:
            errors.append({
                "field": "composition",
                "message": f"脂质 mol% 合计为 {comp_sum}%，超出 95–105% 范围。请调整组分，或先按比例归一到 100% 再评估（系统不会自动改值）。",
            })
        elif component_rows and abs(comp_sum - 100.0) > 1e-6:
            warnings.append({
                "field": "composition",
                "code": "COMPOSITION_NOT_EXACTLY_100",
                "message": f"脂质 mol% 合计为 {comp_sum}%，在 ±{tolerance:g}% 容差内；系统不会自动归一化，预测按输入原值计算。",
            })

        # 4) 描述符从离子化脂质注册表补齐（仅缺失时；不覆盖用户输入）
        derived_fields = {}
        ion = resolved.get("ionizable")
        if ion and ion.get("known"):
            desc = self.lipids.descriptors_for(ion["canonical_name"])
            for f in DESCRIPTOR_FIELDS:
                if f not in normalized and f in desc:
                    normalized[f] = desc[f]["value"]
                    derived_fields[f] = {
                        "value": desc[f]["value"],
                        "source": desc[f]["source"],
                        "from_lipid": ion["canonical_name"],
                    }
            if ion.get("raw") != ion["canonical_name"]:
                derived_fields["_ionizable_alias"] = {
                    "raw": ion["raw"], "canonical": ion["canonical_name"], "source": "lipid_registry_alias",
                }

        # 5) 分组输出（供前端/记录阅读）
        groups = {"composition": {}, "properties": {}, "process": {}, "payload": {}}
        for k, v in normalized.items():
            if k in ["ionizable_lipid", "ionizable_lipid_mol_pct", "helper_lipid", "helper_lipid_mol_pct",
                     "sterol", "sterol_mol_pct", "peg_lipid", "peg_lipid_mol_pct",
                     "extra_lipid", "extra_lipid_mol_pct"]:
                groups["composition"][k] = v
            elif k in DESCRIPTOR_FIELDS:
                groups["properties"][k] = v
            elif k in ["mixing_method", "mrna_payload", "nucleoside_modification"]:
                groups["payload"][k] = v
            else:
                groups["process"][k] = v

        return {
            "ok": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "input_raw": payload,
            "input_normalized": normalized,
            "groups": groups,
            "resolved_lipids": {
                slot: {
                    "raw": r["raw"], "canonical_name": r["canonical_name"], "known": r["known"],
                    "class_ok": r["class_ok"], "lipid_id": r.get("lipid_id"),
                    "classes": r.get("classes", []), "reason": r.get("reason"),
                }
                for slot, r in resolved.items()
            },
            "composition": {
                "sum_mol_pct": comp_sum,
                "tolerance_pct": tolerance,
                "within_tolerance": sum_ok,
                "exactly_100": abs(comp_sum - 100.0) <= 1e-6 if component_rows else False,
                "components": component_rows,
                "active_slot_count": len(active_slots),
            },
            "derived_fields": derived_fields,
        }

    # ------------------------------------------------------------------
    # 评估
    # ------------------------------------------------------------------
    def preview(self, payload: dict) -> dict:
        return self.validate_and_preview(payload)

    def evaluate(self, payload: dict, include_sensitivity: bool = True, requested_targets: list[str] | None = None) -> dict:
        preview = self.validate_and_preview(payload)
        if not preview["ok"]:
            raise ValidationErrorPayload(preview["errors"], preview)
        supplied = preview["input_normalized"]
        predictions = []
        unavailable = []
        if requested_targets:
            available_keys = [t["target_key"] for t in self.targets.ready_models()]
            for k in requested_targets:
                if k not in available_keys:
                    raise ValidationErrorPayload([{"field": "targets", "message": f"目标 {k} 尚未开放预测或不存在；可用目标：{', '.join(available_keys)}"}], preview)
            target_list = [k for k in available_keys if k in requested_targets]
        else:
            target_list = [m["target_key"] for m in self.artifacts.model_registry.get("models", [])]
        for target_key in target_list:
            try:
                p = self.models.predict_target(target_key, supplied, with_sensitivity=include_sensitivity)
                predictions.append(p)
            except Exception as e:
                unavailable.append({"target_key": target_key, "reason": f"{type(e).__name__}: {e}"})
        if not predictions:
            raise RuntimeError("所有模型均不可用：" + "; ".join(x["reason"] for x in unavailable))
        exploratory = []
        phys_keys = {"phys:size_nm", "phys:pdi", "phys:ee_pct", "phys:zeta_potential_mv"}
        pred_keys = {p["target_key"] for p in predictions}
        if phys_keys <= pred_keys and hasattr(self.models, "predict_exploratory_efficacy"):
            try:
                phys_values = {p["target_key"]: p["value"] for p in predictions
                               if p["target_key"] in phys_keys}
                exploratory = self.models.predict_exploratory_efficacy(supplied, phys_values)
            except Exception:
                exploratory = []
        record = build_prediction_record(
            app_version=self.config.APP_VERSION,
            dataset_version=self.artifacts.dataset_manifest["dataset_version"],
            input_raw=payload,
            input_normalized=supplied,
            derived_fields=preview["derived_fields"],
            predictions=predictions,
        )
        return {
            "app_version": self.config.APP_VERSION,
            "dataset_version": self.artifacts.dataset_manifest["dataset_version"],
            "input_preview": preview,
            "predictions": predictions,
            "exploratory_efficacy": exploratory,
            "unavailable_targets": unavailable,
            "prediction_record": record,
            "warnings": [w["message"] for w in preview["warnings"]] + [
                f"目标 {u['target_key']} 当前模型不可用，已从本次结果中省略。" for u in unavailable
            ] + (["效力指标为研究性估计，模型未达可靠预测标准，仅供参考，不参与决策。"] if exploratory else []),
        }

    @staticmethod
    def _base_lipid_ratios(norm: dict) -> list[float] | None:
        vals = []
        for key in BASE_LIPID_MOL_FIELDS:
            v = norm.get(key)
            if v is None:
                return None
            try:
                vals.append(float(v))
            except (TypeError, ValueError):
                return None
        total = sum(vals)
        if total <= 1e-12:
            return None
        return [v / total for v in vals]

    @classmethod
    def _base_ratios_rescaled(cls, a_norm: dict, b_norm: dict) -> bool:
        """基础四脂质比例不变、仅整体缩放时返回 True（如加入额外组分后按比例归一到 100%）。"""
        if any(a_norm.get(k) != b_norm.get(k) for k in BASE_LIPID_NAME_FIELDS):
            return False
        ra = cls._base_lipid_ratios(a_norm)
        rb = cls._base_lipid_ratios(b_norm)
        if ra is None or rb is None:
            return False
        return all(abs(x - y) <= 5e-3 for x, y in zip(ra, rb))

    def _changed_fields(self, a_norm: dict, b_norm: dict) -> list[dict]:
        raw = []
        for k in sorted(set(a_norm) | set(b_norm)):
            if a_norm.get(k) != b_norm.get(k):
                raw.append({"field": k, "case_a": a_norm.get(k), "case_b": b_norm.get(k)})
        extra_raw = [d for d in raw if d["field"] in EXTRA_COMPONENT_FIELDS]
        base_mol_raw = [d for d in raw if d["field"] in BASE_LIPID_MOL_FIELDS]
        other_raw = [d for d in raw if d["field"] not in EXTRA_COMPONENT_FIELDS and d["field"] not in BASE_LIPID_MOL_FIELDS]
        logical: list[dict] = []
        if extra_raw:
            rescaled = bool(base_mol_raw) and self._base_ratios_rescaled(a_norm, b_norm)
            if base_mol_raw and not rescaled:
                logical.extend(base_mol_raw)
            entry = {
                "field": "extra_component",
                "case_a": {"name": a_norm.get("extra_lipid"), "mol_pct": a_norm.get("extra_lipid_mol_pct")},
                "case_b": {"name": b_norm.get("extra_lipid"), "mol_pct": b_norm.get("extra_lipid_mol_pct")},
                "paired_fields": list(EXTRA_COMPONENT_FIELDS),
            }
            if rescaled:
                entry["composition_rescaled"] = True
            logical.append(entry)
        else:
            logical.extend(base_mol_raw)
        logical.extend(other_raw)
        return logical

    @staticmethod
    def _exploratory_compare_rows(a_eval: dict, b_eval: dict) -> list[dict]:
        b_by = {x.get("target_key"): x for x in (b_eval.get("exploratory_efficacy") or [])}
        rows = []
        for a in a_eval.get("exploratory_efficacy") or []:
            tk = a.get("target_key")
            b = b_by.get(tk)
            if not a.get("available") or not b or not b.get("available"):
                continue
            va, vb = a.get("value"), b.get("value")
            if va is None or vb is None:
                continue
            rows.append({
                "target_key": tk,
                "label": a.get("label"),
                "unit": a.get("unit"),
                "value_a": float(va),
                "value_b": float(vb),
                "available": True,
            })
        return rows

    def compare(self, case_a: dict, case_b: dict, target_keys: list[str] | None = None) -> dict:
        a_prev = self.validate_and_preview(case_a)
        b_prev = self.validate_and_preview(case_b)
        errors = []
        if not a_prev["ok"]:
            errors.extend({"case": "A", **e} for e in a_prev["errors"])
        if not b_prev["ok"]:
            errors.extend({"case": "B", **e} for e in b_prev["errors"])
        if errors:
            raise ValidationErrorPayload(errors, {"case_a": a_prev, "case_b": b_prev})
        a_norm, b_norm = a_prev["input_normalized"], b_prev["input_normalized"]
        changed = self._changed_fields(a_norm, b_norm)
        multi_allowed = True
        a_eval = self.evaluate(case_a, include_sensitivity=False, requested_targets=target_keys)
        b_eval = self.evaluate(case_b, include_sensitivity=False, requested_targets=target_keys)
        b_by_target = {p["target_key"]: p for p in b_eval["predictions"]}
        rows = []
        same_model = True
        for pa in a_eval["predictions"]:
            tk = pa["target_key"]
            pb = b_by_target.get(tk)
            if not pb:
                continue
            model_same = (
                pa["model"]["model_id"] == pb["model"]["model_id"]
                and pa["model"]["version"] == pb["model"]["version"]
                and pa["model"]["artifact_sha256"] == pb["model"]["artifact_sha256"]
            )
            same_model = same_model and model_same
            delta = pb["value"] - pa["value"]
            rows.append({
                "target_key": tk,
                "label": pa["label"],
                "unit": pa["unit"],
                "value_a": pa["value"],
                "value_b": pb["value"],
                "delta": delta,
                "relative_change_pct": (delta / pa["value"] * 100.0) if abs(pa["value"]) > 1e-12 else None,
                "readiness": pa["readiness"],
                "domain_a": pa["domain"]["status"],
                "domain_b": pb["domain"]["status"],
                "model_id": pa["model"]["model_id"],
                "model_version": pa["model"]["version"],
                "model_same": model_same,
            })
        efficacy_rows = self._exploratory_compare_rows(a_eval, b_eval)
        warnings = [
            "A/B 对比只显示模型预测差异，不代表因果效应；若变化字段接近适用域边界，差异可能由外推导致。",
        ]
        if efficacy_rows:
            warnings.append("效力对比为研究性估计，未达可靠预测标准，仅供参考，不参与正式预测与决策。")
        return {
            "changed_fields": changed,
            "multi_variable_allowed": multi_allowed,
            "same_model_versions": same_model,
            "rows": rows,
            "exploratory_efficacy_rows": efficacy_rows,
            "warnings": warnings,
            "dataset_version": self.artifacts.dataset_manifest["dataset_version"],
        }