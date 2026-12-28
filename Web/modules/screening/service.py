# -*- coding: utf-8 -*-
"""Candidate Explorer（Virtual Screening）服务。

只做预训练 Limited 模型的批量推理、适用域过滤、Pareto 前沿与多样性分组；
不做多目标加权综合评分，也不宣称“最佳配方”。
"""
from __future__ import annotations

import math
import time

import numpy as np


class ScreeningValidationError(ValueError):
    def __init__(self, errors: list[dict]):
        super().__init__("筛选参数校验未通过")
        self.errors = errors


class ScreeningService:
    def __init__(self, app_config, artifacts, lipid_registry, target_registry, model_provider):
        self.config = app_config
        self.artifacts = artifacts
        self.lipids = lipid_registry
        self.targets = target_registry
        self.models = model_provider
        self.limits = app_config.limits()
        self.allowed_process = {
            "buffer_ph", "np_ratio", "flow_rate_ratio", "total_flow_rate",
            "total_lipid_conc_mm", "mixing_method", "mrna_payload", "nucleoside_modification",
        }

    def _resolve_list(self, names, expected_class, field, errors):
        if not isinstance(names, list) or not names:
            errors.append({"field": field, "message": f"{field} 必须为非空数组"})
            return []
        out = []
        seen = set()
        for raw in names:
            r = self.lipids.resolve(str(raw), expected_class)
            if not r["known"]:
                errors.append({"field": field, "message": r["reason"]})
                continue
            if not r["class_ok"]:
                errors.append({"field": field, "message": r["reason"]})
                continue
            if r["canonical_name"] not in seen:
                seen.add(r["canonical_name"])
                out.append(r["canonical_name"])
        return out

    def _resolve_one(self, raw, expected_class, field, errors):
        if raw is None or str(raw).strip() == "":
            errors.append({"field": field, "message": f"{field} 为必填"})
            return None
        r = self.lipids.resolve(str(raw), expected_class)
        if not r["known"] or not r["class_ok"]:
            errors.append({"field": field, "message": r.get("reason") or f"{field} 无效"})
            return None
        return r["canonical_name"]

    def run(self, payload: dict) -> dict:
        t0 = time.time()
        errors = []
        if not isinstance(payload, dict):
            raise ScreeningValidationError([{"field": "_input", "message": "输入必须为 JSON 对象"}])
        feature_flags = self.config.features()
        if not feature_flags.get("screening", False):
            raise ScreeningValidationError([{"field": "feature", "message": "Candidate Explorer 当前未启用"}])

        ion_list = self._resolve_list(payload.get("ionizable_lipids"), "Ionizable", "ionizable_lipids", errors)
        helper_list = self._resolve_list(payload.get("helper_lipids"), "Helper", "helper_lipids", errors)
        sterol = self._resolve_one(payload.get("sterol", "Cholesterol"), "Sterol", "sterol", errors)
        peg_list = self._resolve_list(payload.get("peg_lipids", ["DMG(C14:0)-PEG2000"]), "PEG-lipid", "peg_lipids", errors)
        extra_raw = payload.get("extra_lipid")
        extra = None
        if extra_raw is not None and str(extra_raw).strip() != "":
            extra = self._resolve_one(extra_raw, "Additional", "extra_lipid", errors)
        extra_pct = 5.0 if extra else 0.0
        max_ident = int(self.limits.get("max_candidate_identities", 12))
        if len(ion_list) > max_ident or len(helper_list) > max_ident or len(peg_list) > max_ident:
            errors.append({"field": "identities", "message": f"单类脂质候选身份最多 {max_ident} 个，请缩小筛选范围"})
        peg_mols_raw = payload.get("peg_mol_pcts", [1.5])
        if not isinstance(peg_mols_raw, list) or not peg_mols_raw:
            errors.append({"field": "peg_mol_pcts", "message": "peg_mol_pcts 必须为非空数组"})
            peg_mols = []
        else:
            peg_mols = []
            for i, v in enumerate(peg_mols_raw):
                try:
                    x = float(v)
                except Exception:
                    errors.append({"field": f"peg_mol_pcts[{i}]", "message": "必须为数值"})
                    continue
                if not math.isfinite(x) or x <= 0 or x > 50:
                    errors.append({"field": f"peg_mol_pcts[{i}]", "message": "PEG mol% 须在 (0, 50] 内"})
                    continue
                if x not in peg_mols:
                    peg_mols.append(x)
            if len(peg_mols) > 12:
                errors.append({"field": "peg_mol_pcts", "message": "PEG mol% 档位最多 12 个"})
        def num_field(name, default, lo, hi):
            v = payload.get(name, default)
            if isinstance(v, bool):
                errors.append({"field": name, "message": "必须为数值"})
                return default
            try:
                x = float(v)
            except Exception:
                errors.append({"field": name, "message": "必须为数值"})
                return default
            if not math.isfinite(x) or x < lo or x > hi:
                errors.append({"field": name, "message": f"须在 [{lo}, {hi}] 内"})
                return default
            return x
        helper_pct = num_field("helper_mol_pct", 10.0, 0.5, 60.0)
        sterol_pct = num_field("sterol_mol_pct", 38.5, 0.5, 80.0)
        process = payload.get("process", {}) or {}
        process_clean = {}
        if not isinstance(process, dict):
            errors.append({"field": "process", "message": "process 必须为对象"})
            process = {}
        for k, v in process.items():
            if k not in self.allowed_process:
                errors.append({"field": f"process.{k}", "message": f"不支持的工艺字段：{k}"})
                continue
            if v is None or (isinstance(v, str) and v.strip() == ""):
                continue
            if k in ("mixing_method", "mrna_payload", "nucleoside_modification"):
                s = str(v).strip()
                if len(s) > 200:
                    errors.append({"field": f"process.{k}", "message": "文本最长 200 字符"})
                    continue
                process_clean[k] = s
            else:
                if isinstance(v, bool):
                    errors.append({"field": f"process.{k}", "message": "必须为数值"})
                    continue
                try:
                    x = float(v)
                except Exception:
                    errors.append({"field": f"process.{k}", "message": "必须为数值"})
                    continue
                ranges = {"buffer_ph": (0, 14), "np_ratio": (0, 100), "flow_rate_ratio": (0, 1000),
                          "total_flow_rate": (0, 10000), "total_lipid_conc_mm": (0, 1000)}
                lo, hi = ranges[k]
                if not math.isfinite(x) or x < lo or x > hi:
                    errors.append({"field": f"process.{k}", "message": f"须在 [{lo}, {hi}] 内"})
                    continue
                process_clean[k] = x

        rank_by = str(payload.get("rank_by", "phys:ee_pct") or "phys:ee_pct")
        model_targets = [m["target_key"] for m in self.artifacts.model_registry.get("models", [])]
        exploratory_list = self.models.exploratory_registry().get("targets", []) if hasattr(self.models, "exploratory_registry") else []
        exploratory_all = {t["target_key"]: t for t in exploratory_list if t.get("target_key")}
        exploratory_available = {k: v for k, v in exploratory_all.items() if v.get("available")}
        rank_is_efficacy = rank_by in exploratory_available
        if rank_by not in model_targets and not rank_is_efficacy:
            if rank_by in exploratory_all:
                t = exploratory_all[rank_by]
                errors.append({"field": "rank_by", "message": f"目标不可用：{t.get('label') or rank_by}（{t.get('reason') or '数据不足，未训练'}）"})
            else:
                allowed = ", ".join(model_targets + list(exploratory_available.keys()))
                errors.append({"field": "rank_by", "message": f"rank_by 必须为可用目标之一：{allowed}"})
        if rank_is_efficacy:
            rank_meta = exploratory_available[rank_by]
            rank_label = rank_meta.get("label") or rank_by
            rank_short = rank_meta.get("short") or rank_label
            rank_unit = rank_meta.get("unit") or "—"
        else:
            rt = self.targets.get(rank_by) or {}
            rank_label = rt.get("label") or rank_by
            rank_short = rank_label
            rank_unit = rt.get("unit") or "—"
        top_n_raw = payload.get("top_n", 15)
        try:
            top_n = int(top_n_raw)
        except Exception:
            errors.append({"field": "top_n", "message": "top_n 必须为整数"})
            top_n = 15
        if top_n < 1 or top_n > 100:
            errors.append({"field": "top_n", "message": "top_n 须在 1–100 之间"})
            top_n = max(1, min(100, top_n))
        drop_ood = bool(payload.get("drop_out_of_domain", True))
        objective_targets = payload.get("objective_targets", ["phys:size_nm", "phys:pdi", "phys:ee_pct"])
        if not isinstance(objective_targets, list) or not objective_targets:
            errors.append({"field": "objective_targets", "message": "objective_targets 必须为非空数组"})
            objective_targets = ["phys:size_nm", "phys:pdi", "phys:ee_pct"]
        for ot in objective_targets:
            if ot not in model_targets:
                errors.append({"field": "objective_targets", "message": f"不支持的目标：{ot}"})

        max_candidates = int(self.limits.get("max_candidates", 5000))
        max_identity = int(self.limits.get("max_candidate_identities", 12))
        estimated = len(ion_list) * len(helper_list) * len(peg_list) * max(1, len(peg_mols)) if not errors else 0
        if estimated > max_candidates:
            errors.append({"field": "grid", "message": f"候选组合数 {estimated} 超过上限 {max_candidates}，请减少脂质身份或 mol% 档位"})
        if errors:
            raise ScreeningValidationError(errors)

        rows = []
        invalid_ratio = 0
        for ion in ion_list:
            for helper in helper_list:
                for peg in peg_list:
                    for peg_pct in peg_mols:
                        ion_pct = round(100.0 - helper_pct - sterol_pct - peg_pct - extra_pct, 6)
                        if ion_pct <= 0:
                            invalid_ratio += 1
                            continue
                        row = {
                            "ionizable_lipid": ion,
                            "ionizable_lipid_mol_pct": ion_pct,
                            "helper_lipid": helper,
                            "helper_lipid_mol_pct": helper_pct,
                            "sterol": sterol,
                            "sterol_mol_pct": sterol_pct,
                            "peg_lipid": peg,
                            "peg_lipid_mol_pct": peg_pct,
                        }
                        if extra:
                            row["extra_lipid"] = extra
                            row["extra_lipid_mol_pct"] = extra_pct
                        row.update(process_clean)
                        rows.append(row)
        if not rows:
            raise ScreeningValidationError([{"field": "grid", "message": "没有合法的候选配方（mol% 合计均无效）"}])

        batch = self.models.predict_candidates(rows)
        per_target = batch["targets"]
        candidates = []
        for idx, base_row in enumerate(rows):
            preds, domains = {}, {}
            for tk, td in per_target.items():
                preds[tk] = td["predictions"][idx]
                domains[tk] = td["domain_statuses"][idx]
            any_ood = any(s == "out_of_domain" for s in domains.values())
            any_border = any(s == "borderline" for s in domains.values())
            overall_domain = "out_of_domain" if any_ood else ("borderline" if any_border else "in_domain")
            candidates.append({
                "candidate_number": idx + 1,
                "input": dict(base_row),
                "predictions": preds,
                "domains": domains,
                "domain_status": overall_domain,
                "out_of_domain": any_ood,
            })

        eff_model_meta = None
        if rank_is_efficacy:
            try:
                eff_batch = self.models.predict_exploratory_candidates(
                    rank_by, rows, [c["predictions"] for c in candidates])
            except Exception:
                raise ScreeningValidationError([{
                    "field": "rank_by",
                    "message": f"所选效力研究性估计（{rank_label}）暂不可用，请改用其他排序目标",
                }])
            eff_values = eff_batch.get("values") or []
            if len(eff_values) != len(candidates) or not all(math.isfinite(float(v)) for v in eff_values):
                raise ScreeningValidationError([{
                    "field": "rank_by",
                    "message": f"所选效力研究性估计（{rank_label}）未返回有效数值，请改用其他排序目标",
                }])
            for c, v in zip(candidates, eff_values):
                c["exploratory_efficacy"] = {rank_by: float(v)}
            eff_model_meta = {
                "target_key": rank_by,
                "label": rank_label,
                "short": rank_short,
                "unit": rank_unit,
                "uses_phys_context": bool(eff_batch.get("uses_phys_context")),
                "model": eff_batch.get("model"),
                "metrics": eff_batch.get("metrics"),
                "n_papers": eff_batch.get("n_papers"),
            }

        total_scored = len(candidates)
        n_ood = sum(1 for c in candidates if c["out_of_domain"])
        kept = [c for c in candidates if (not c["out_of_domain"]) or (not drop_ood)]

        # 排序（不做跨目标加权分数）
        def direction_for(tk):
            if tk in exploratory_available:
                return "higher"
            t = self.targets.get(tk) or {}
            return t.get("direction", "context")
        def rank_key(c):
            if rank_is_efficacy:
                return -float(c["exploratory_efficacy"][rank_by])
            val = float(c["predictions"][rank_by])
            d = direction_for(rank_by)
            if d == "lower":
                return val
            if d == "higher":
                return -val
            med = float((self.targets.get(rank_by) or {}).get("median") or 0.0)
            return abs(val - med)
        kept_sorted = sorted(kept, key=rank_key)

        # Pareto 前沿（objective_targets 中方向为 lower/higher 的目标）
        pareto_targets = [ot for ot in objective_targets if direction_for(ot) in ("lower", "higher")]
        pareto_ids = set()
        pareto_note = ""
        if len(pareto_targets) >= 2 and kept:
            mat = np.zeros((len(kept), len(pareto_targets)), dtype=float)
            for j, ot in enumerate(pareto_targets):
                vals = np.array([float(c["predictions"][ot]) for c in kept], dtype=float)
                mat[:, j] = vals if direction_for(ot) == "lower" else -vals
            dominated = np.zeros(len(kept), dtype=bool)
            for i in range(len(kept)):
                le = np.all(mat <= mat[i], axis=1)
                lt = np.any(mat < mat[i], axis=1)
                if np.any(le & lt):
                    dominated[i] = True
            for i, c in enumerate(kept):
                if not dominated[i]:
                    pareto_ids.add(c["candidate_number"])
        elif len(pareto_targets) < 2:
            pareto_note = "少于两个可比较方向的目标，未计算 Pareto 前沿。"

        # 多样性分组：按 ionizable × helper 拓扑分组，组内排名最前者为代表
        clusters = {}
        for c in kept_sorted:
            key = (c["input"]["ionizable_lipid"], c["input"]["helper_lipid"])
            clusters.setdefault(key, []).append(c)
        cluster_reps = set()
        for key, members in clusters.items():
            rep = members[0]
            cluster_reps.add(rep["candidate_number"])
            cid = f"cluster_{key[0]}__{key[1]}"
            for m in members:
                m["cluster_id"] = cid
                m["cluster_size"] = len(members)
                m["is_cluster_representative"] = (m["candidate_number"] == rep["candidate_number"])

        top_ids = {c["candidate_number"] for c in kept_sorted[:top_n]}
        display_ids = top_ids | pareto_ids
        for c in kept_sorted:
            if c["candidate_number"] in display_ids:
                c["is_pareto"] = c["candidate_number"] in pareto_ids
                c["in_top_n"] = c["candidate_number"] in top_ids
        display = [c for c in kept_sorted if c["candidate_number"] in display_ids]
        # 标记排名
        for i, c in enumerate(kept_sorted, start=1):
            c["rank"] = i
        display_ids_sorted = sorted(display_ids, key=lambda cid: next(c["rank"] for c in display if c["candidate_number"] == cid))

        # 每候选的输入预览/自动补齐字段（取并集）
        auto_filled = sorted(set(
            f for td in per_target.values() for f in td.get("auto_filled_fields", [])
        ))
        model_versions = {
            tk: {"model_id": td["model_id"], "version": td["version"], "status": td["status"]}
            for tk, td in per_target.items()
        }

        # 实验计划：优先 cluster representative（去冗余）
        plan = []
        for c in kept_sorted:
            if c.get("is_cluster_representative") and len(plan) < 10:
                plan_item = {
                    "candidate_number": c["candidate_number"],
                    "input": c["input"],
                    "predictions": {k: round(v, 4) for k, v in c["predictions"].items()},
                    "domain_status": c["domain_status"],
                    "cluster_id": c["cluster_id"],
                    "rationale": "该 ionizable × helper 组内按当前排序目标的代表候选；仅为优先验证候选，不是最佳配方结论。",
                }
                if c.get("exploratory_efficacy"):
                    plan_item["exploratory_efficacy"] = {
                        k: round(float(v), 4) for k, v in c["exploratory_efficacy"].items()
                    }
                plan.append(plan_item)

        elapsed = round(time.time() - t0, 3)
        notes = [
            "所有候选的预测均来自探索性参考模型（包封率有一定排序能力，粒径/PDI/Zeta 信号较弱），不能当作实验成功率或定量依据。",
            "适用域使用 core.screening.DomainChecker 的马氏距离三态判定；域外候选默认剔除。",
            "Pareto 前沿基于选定客观方向；没有合成跨目标可信度或加权综合评分。",
            "Winner's Curse：排序靠前可能是小样本/模型误差造成的高估，需要独立实验验证。",
        ]
        if rank_is_efficacy:
            notes.append(
                f"当前按效力研究性估计（{rank_label}）排序：该估计未达可靠预测标准，仅供探索性参考、不参与决策；适用域判定仍基于四项理化模型。"
            )
        if extra:
            notes.append(f"额外组分 {extra} 按固定 {extra_pct:g} mol% 生成，可电离脂质相应减少。")
        if invalid_ratio:
            notes.append(f"有 {invalid_ratio} 个组合因 ionizable mol% ≤ 0 被剔除。")
        if pareto_note:
            notes.append(pareto_note)
        if auto_filled:
            notes.append(f"模型自动补齐的字段：{', '.join(auto_filled)}")

        return {
            "candidates": display,
            "ranked_order_ids": [c["candidate_number"] for c in kept_sorted],
            "experiment_plan": plan,
            "meta": {
                "n_generated": len(rows) + invalid_ratio,
                "n_invalid_ratio": invalid_ratio,
                "n_scored": total_scored,
                "n_out_of_domain": n_ood,
                "n_kept": len(kept),
                "n_displayed": len(display),
                "n_pareto": len(pareto_ids),
                "n_clusters": len(clusters),
                "rank_by": rank_by,
                "rank_kind": "exploratory_efficacy" if rank_is_efficacy else "phys",
                "rank_by_label": rank_label,
                "rank_by_short": rank_short,
                "rank_by_unit": rank_unit,
                "exploratory_rank_model": eff_model_meta,
                "rank_direction": direction_for(rank_by),
                "objective_targets": objective_targets,
                "pareto_targets_used": pareto_targets,
                "drop_out_of_domain": drop_ood,
                "top_n": top_n,
                "model_versions": model_versions,
                "dataset_version": self.artifacts.dataset_manifest["dataset_version"],
                "auto_filled_fields": auto_filled,
                "elapsed_seconds": elapsed,
                "notes": notes,
                "caveat": "Experiment-prioritized candidates（优先验证候选），不是“最佳 LNP 配方”。",
                "base_process": process_clean,
            },
        }