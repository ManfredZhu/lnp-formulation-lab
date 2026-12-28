# -*- coding: utf-8 -*-
"""Target / Literature 注册表访问。"""
from __future__ import annotations


class TargetRegistry:
    def __init__(self, artifact_provider):
        self.provider = artifact_provider
        self.raw = artifact_provider.target_registry
        self._items = self.raw.get("targets", [])
        self._by_key = {t["target_key"]: t for t in self._items}

    @property
    def version(self) -> str:
        return self.raw.get("registry_version", "unknown")

    def list(self) -> list[dict]:
        return list(self._items)

    def get(self, key: str) -> dict | None:
        return self._by_key.get(key)

    def phys_targets(self) -> list[dict]:
        return [t for t in self._items if t["target_key"].startswith("phys:")]

    def ready_models(self) -> list[dict]:
        return [t for t in self._items if t.get("model_id") and t.get("readiness") in ("Ready", "Limited")]

    def input_fields(self, key: str) -> list[dict]:
        t = self.get(key)
        return t.get("input_fields", []) if t else []


class LiteratureRegistry:
    def __init__(self, artifact_provider):
        self.raw = artifact_provider.literature_registry
        self.entries = self.raw.get("entries", [])
        self.by_ref = {e["reference_id"]: e for e in self.entries}
        self.by_numeric = {int(e["numeric_id"]): e for e in self.entries}

    def get(self, ref_id: str | int) -> dict | None:
        if isinstance(ref_id, int):
            return self.by_numeric.get(ref_id)
        s = str(ref_id).strip()
        if s.isdigit():
            return self.by_numeric.get(int(s))
        if s.upper().startswith("P") and s[1:].isdigit():
            return self.by_ref.get(f"P{int(s[1:]):02d}")
        return None

    def ref_label(self, numeric_id) -> str:
        try:
            return f"P{int(numeric_id):02d}"
        except Exception:
            return str(numeric_id)