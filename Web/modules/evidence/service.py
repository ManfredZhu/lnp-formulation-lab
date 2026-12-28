# -*- coding: utf-8 -*-
"""Evidence 模块：数据集、目标、模型卡与审计证据。"""
from __future__ import annotations

import json

from infrastructure.serialize import clean_json


def _exploratory_safe_key(target_key: str) -> str:
    return str(target_key).replace(":", "__").replace("#", "__")


class EvidenceService:
    def __init__(self, artifacts, target_registry, model_provider, data_provider):
        self.artifacts = artifacts
        self.targets = target_registry
        self.models = model_provider
        self.data = data_provider

    def overview(self) -> dict:
        manifest = self.artifacts.manifest
        dm = self.artifacts.dataset_manifest
        dataset_card = self.artifacts.dataset_card
        model_registry = self.artifacts.model_registry
        audit = self.artifacts.feature_audit
        models = []
        for m in model_registry.get("models", []):
            target = self.artifacts.target(m["target_key"]) or {}
            models.append({
                "model_id": m["model_id"],
                "target_key": m["target_key"],
                "label": target.get("label"),
                "unit": target.get("unit"),
                "version": m["version"],
                "algorithm": m["algorithm"],
                "status": m["status"],
                "readiness": m["readiness"],
                "feature_group": m["feature_group"],
                "metrics": m.get("metrics", {}),
                "sha256": m["sha256"],
                "path": m["path"],
            })
        exploratory_models = []
        try:
            explore_reg = self.models.exploratory_registry()
        except Exception:
            explore_reg = {"targets": []}
        for e in explore_reg.get("targets", []):
            if not e.get("available"):
                continue
            metrics = e.get("metrics") or {}
            exploratory_models.append({
                "target_key": e["target_key"],
                "formal_target_key": e.get("formal_target_key"),
                "label": e.get("label") or e["target_key"],
                "short": e.get("short") or e.get("label") or e["target_key"],
                "unit": e.get("unit") or "",
                "algorithm": e.get("algorithm"),
                "algorithm_name": e.get("algorithm_name"),
                "model_id": e.get("model_id"),
                "version": e.get("version", "v1"),
                "uses_phys_context": bool(e.get("uses_phys_context")),
                "metrics": {
                    "r2": metrics.get("r2"),
                    "rmse": metrics.get("rmse"),
                    "mae": metrics.get("mae"),
                    "n": metrics.get("n", e.get("n")),
                    "n_papers": metrics.get("n_papers", e.get("n_papers")),
                },
                "warnings": e.get("warnings") or [],
            })
        targets = []
        for t in self.targets.list():
            targets.append({
                "target_key": t["target_key"], "label": t["label"], "unit": t["unit"],
                "readiness": t["readiness"], "readiness_reason": t["readiness_reason"],
                "model_id": t.get("model_id"), "n_valid_rows": t.get("n_valid_rows", 0),
                "n_groups": t.get("n_groups", 0), "median": t.get("median"),
                "definition": t["definition"], "limitations": t.get("limitations", []),
            })
        audit_rows = []
        for tk, r in audit.get("targets", {}).items():
            audit_rows.append({
                "target_key": tk,
                "label": (self.artifacts.target(tk) or {}).get("label"),
                "A": r["A"]["metrics"], "B": r["B"]["metrics"], "C": r["C"]["metrics"],
                "n_features": {"A": r["A"]["n_features"], "B": r["B"]["n_features"], "C": r["C"]["n_features"]},
                "leakage_check": r.get("target_leakage_check"),
                "selected_group": r.get("selected_group"),
            })
        return {
            "manifest": manifest,
            "dataset_manifest": dm,
            "dataset_card": dataset_card,
            "model_registry": model_registry,
            "models": models,
            "exploratory_models": exploratory_models,
            "targets": targets,
            "audit": {"audit_version": audit.get("audit_version"), "protocol": audit.get("protocol"), "groups": audit.get("groups"), "rows": audit_rows},
            "coverage": dataset_card.get("target_coverage", []),
            "feature_groups": self.artifacts.feature_groups,
            "units": self.artifacts.units,
            "dataset_changelog": self.artifacts.dataset_changelog,
            "conflict_register": self.artifacts.conflict_register,
            "integrity": self.artifacts.integrity_report(),
        }

    def model_card(self, target_key: str) -> dict:
        if not self.artifacts.target(target_key):
            raise LookupError(f"未知目标：{target_key}")
        return {
            "model_card": self.artifacts.model_card(target_key),
            "metrics": self.artifacts.model_metrics(target_key),
            "domain": self.artifacts.domain(target_key),
            "coverage": self.artifacts.coverage(target_key),
        }

    def oof(self, target_key: str) -> dict:
        if not self.artifacts.target(target_key):
            raise LookupError(f"未知目标：{target_key}")
        return self.artifacts.oof(target_key)

    def exploratory_oof(self, target_key: str) -> dict:
        reg = self.models.exploratory_registry()
        entry = next((e for e in reg.get("targets", []) if e.get("target_key") == target_key), None)
        if not entry or not entry.get("available"):
            raise LookupError(f"未知或不可用的效力研究性目标：{target_key}")
        path = self.artifacts.web_root / "artifacts" / "exploratory" / "oof" / (_exploratory_safe_key(target_key) + ".json")
        if not path.exists():
            raise LookupError(f"效力研究性目标缺少 OOF 数据：{target_key}")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            raise LookupError(f"效力研究性 OOF 数据无法读取：{target_key}") from e

    def audit(self) -> dict:
        return self.artifacts.feature_audit

    def target_meta(self, target_key: str) -> dict:
        t = self.artifacts.target(target_key)
        if not t:
            raise LookupError(f"未知目标：{target_key}")
        return clean_json(t)

    def algorithm_comparisons(self) -> dict:
        """算法对比索引：按目标聚合回归/分类两类任务（不返回 OOF 明细）。"""
        entries = self.artifacts.model_comparison_entries()
        by_target: dict[str, dict] = {}
        order = []
        for e in entries:
            tk = e.get("target_key")
            task = e.get("task")
            if not tk or task not in ("regression", "classification"):
                continue
            if tk not in by_target:
                order.append(tk)
                by_target[tk] = {
                    "target_key": tk,
                    "label": e.get("label") or tk,
                    "unit": e.get("unit") or "",
                    "tasks": {},
                }
            by_target[tk]["tasks"][task] = {
                "available": True,
                "task_label": e.get("task_label") or task,
                "generated_at": e.get("generated_at"),
                "n_algorithms": e.get("n_algorithms", 0),
                "n_failed": e.get("n_failed", 0),
                "ranking_metric": e.get("ranking_metric"),
            }
        targets = [by_target[tk] for tk in order]
        return {
            "schema_version": "model-comparison-index-v1.0",
            "targets": targets,
        }

    def algorithm_comparison(self, target_key: str, task: str) -> dict:
        if task not in ("regression", "classification"):
            raise LookupError(f"未知任务类型：{task}")
        if not str(target_key).startswith("efficacy:") and not self.artifacts.target(target_key):
            raise LookupError(f"未知目标：{target_key}")
        try:
            data = self.artifacts.model_comparison(target_key, task)
        except FileNotFoundError:
            raise LookupError(f"尚未导出 {target_key} / {task} 的算法对比结果")
        data = clean_json(data)
        ds = data.setdefault("dataset", {})
        if not ds.get("dataset_version"):
            ds["dataset_version"] = self.artifacts.dataset_manifest.get("dataset_version")
        return data

    def literature_observations(self) -> dict:
        """暂不做模型的效力目标：只读文献观察摘要。"""
        cached = getattr(self, "_lit_obs", None)
        if cached is not None:
            return cached
        out = clean_json(self.data.literature_observations())
        self._lit_obs = out
        return out

