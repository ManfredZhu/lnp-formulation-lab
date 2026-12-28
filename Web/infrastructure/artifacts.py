# -*- coding: utf-8 -*-
"""只读注册表与产物访问层。

业务模块不得直接拼路径读 JSON；统一通过 ArtifactProvider。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any


class ArtifactProvider:
    def __init__(self, web_root: Path):
        self.web_root = Path(web_root)
        self.governance_dir = self.web_root / "governance"
        self.artifacts_dir = self.web_root / "artifacts"
        self._cache: dict[str, tuple[float, Any]] = {}
        self._lock = threading.RLock()

    def _load(self, path: Path) -> Any:
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"缺少治理/产物文件：{path}")
        mtime = path.stat().st_mtime
        key = str(path)
        with self._lock:
            if key in self._cache and self._cache[key][0] == mtime:
                return self._cache[key][1]
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        with self._lock:
            self._cache[key] = (mtime, data)
        return data

    def governance(self, name: str) -> Any:
        return self._load(self.governance_dir / name)

    def artifact(self, rel: str) -> Any:
        return self._load(self.artifacts_dir / rel)

    @property
    def manifest(self) -> dict:
        return self.artifact("manifest.json")

    @property
    def dataset_manifest(self) -> dict:
        return self.governance("dataset_manifest.json")

    @property
    def dataset_card(self) -> dict:
        return self.artifact("dataset_card.json")

    @property
    def target_registry(self) -> dict:
        return self.governance("target_registry.json")

    @property
    def lipid_registry(self) -> dict:
        return self.governance("lipid_registry.json")

    @property
    def literature_registry(self) -> dict:
        return self.governance("literature_registry.json")

    @property
    def model_registry(self) -> dict:
        return self.governance("model_registry.json")

    @property
    def feature_audit(self) -> dict:
        return self.artifact("audit/feature_availability.json")

    @property
    def feature_groups(self) -> dict:
        return self.governance("feature_groups.json")

    @property
    def units(self) -> dict:
        return self.governance("units.json")

    @property
    def dataset_changelog(self) -> dict:
        return self.governance("dataset_changelog.json")

    @property
    def conflict_register(self) -> dict:
        return self.governance("conflict_audit_register.json")

    @property
    def golden_cases(self) -> dict:
        return self.artifact("golden_cases.json")

    def targets(self) -> list[dict]:
        return self.target_registry["targets"]

    def target(self, target_key: str) -> dict | None:
        for t in self.targets():
            if t["target_key"] == target_key:
                return t
        return None

    def model_entry(self, model_id: str) -> dict | None:
        for m in self.model_registry["models"]:
            if m["model_id"] == model_id:
                return m
        return None

    def model_for_target(self, target_key: str) -> dict | None:
        for m in self.model_registry["models"]:
            if m["target_key"] == target_key:
                return m
        return None

    def model_version_dir(self, target_key: str, version: str = "v1") -> Path:
        return self.artifacts_dir / "models" / target_key / version

    def model_meta(self, target_key: str, version: str = "v1") -> dict:
        return self._load(self.model_version_dir(target_key, version) / "model_meta.json")

    def preprocessing(self, target_key: str, version: str = "v1") -> dict:
        return self._load(self.model_version_dir(target_key, version) / "preprocessing.json")

    def domain(self, target_key: str, version: str = "v1") -> dict:
        return self._load(self.model_version_dir(target_key, version) / "domain.json")

    def ranges(self, target_key: str, version: str = "v1") -> dict:
        return self._load(self.model_version_dir(target_key, version) / "ranges.json")

    def lipid_support(self, target_key: str, version: str = "v1") -> dict:
        return self._load(self.model_version_dir(target_key, version) / "lipid_support.json")

    def sensitivity_protocol(self, target_key: str, version: str = "v1") -> dict:
        return self._load(self.model_version_dir(target_key, version) / "sensitivity_protocol.json")

    def model_metrics(self, target_key: str) -> dict:
        safe = target_key.replace(":", "__")
        return self.artifact(f"model_metrics/{safe}.json")

    def oof(self, target_key: str) -> dict:
        safe = target_key.replace(":", "__")
        return self.artifact(f"oof/{safe}.json")

    def model_card(self, target_key: str) -> dict:
        safe = target_key.replace(":", "__")
        return self.artifact(f"model_cards/{safe}.json")

    def coverage(self, target_key: str) -> dict:
        safe = target_key.replace(":", "__")
        return self.artifact(f"coverage/{safe}.json")

    def integrity_report(self) -> dict:
        return self.artifact("integrity/file_hashes.json")

    # ---- 终端多算法对比结果（Phase 1：只读展示，不参与正式预测）----
    @property
    def comparisons_dir(self) -> Path:
        return self.artifacts_dir / "model_comparisons"

    def model_comparison_entries(self) -> list[dict]:
        """读取 index.json 中的算法对比条目；不存在或损坏时返回空列表。"""
        idx = self.comparisons_dir / "index.json"
        if not idx.exists():
            return []
        try:
            data = self._load(idx)
        except (OSError, ValueError):
            return []
        entries = data.get("entries") if isinstance(data, dict) else None
        return entries if isinstance(entries, list) else []

    def model_comparison(self, target_key: str, task: str) -> dict:
        safe = target_key.replace(":", "__")
        path = self.comparisons_dir / f"{safe}__{task}.json"
        if not path.exists():
            raise FileNotFoundError(f"尚未导出 {target_key} / {task} 的算法对比结果")
        data = self._load(path)
        if not isinstance(data, dict) or data.get("schema_version") not in (
            "model-comparison-v1.0", "model-comparison-v1.1", "model-comparison-v1.2"
        ):
            raise ValueError("算法对比产物 schema 不受支持")
        return data

