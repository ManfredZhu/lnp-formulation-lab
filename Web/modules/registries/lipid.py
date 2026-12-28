# -*- coding: utf-8 -*-
"""Lipid Registry：规范化脂质名称、类别校验与描述符查表。"""
from __future__ import annotations

import re


SLOT_CLASS = {
    "ionizable": "Ionizable",
    "helper": "Helper",
    "sterol": "Sterol",
    "peg": "PEG-lipid",
    "extra": "Additional",
}

SLOT_FIELDS = {
    "ionizable": ("ionizable_lipid", "ionizable_lipid_mol_pct"),
    "helper": ("helper_lipid", "helper_lipid_mol_pct"),
    "sterol": ("sterol", "sterol_mol_pct"),
    "peg": ("peg_lipid", "peg_lipid_mol_pct"),
    "extra": ("extra_lipid", "extra_lipid_mol_pct"),
}


def _norm(name: str) -> str:
    s = str(name or "").strip()
    s = re.sub(r"\s+", " ", s)
    return s.casefold()


class LipidRegistry:
    def __init__(self, artifact_provider):
        self.raw = artifact_provider.lipid_registry
        self.lipids = self.raw.get("lipids", [])
        self.by_id = {x["lipid_id"]: x for x in self.lipids}
        self.by_canonical = {x["canonical_name"].casefold(): x for x in self.lipids}
        self.alias_index = {}
        for item in self.lipids:
            self.alias_index[_norm(item["canonical_name"])] = item
            for a in item.get("aliases", []):
                self.alias_index.setdefault(_norm(a), item)

    def resolve(self, raw_name: str, expected_class: str | None = None) -> dict:
        raw = str(raw_name or "").strip()
        if not raw:
            return {"raw": raw, "known": False, "canonical_name": "", "class_ok": False, "reason": "名称为空"}
        item = self.alias_index.get(_norm(raw))
        if item is None:
            # 保守归一：只识别已知语境后缀，不做宽泛模糊匹配
            low = _norm(raw)
            if low.startswith("alc-0315") and "placebo" in low:
                item = self.by_canonical.get("alc-0315")
            elif low.startswith("pl14") and "pama" in low:
                item = self.by_canonical.get("pl14")
        if item is None:
            return {
                "raw": raw, "known": False, "canonical_name": raw, "lipid_id": None,
                "lipid_class": None, "classes": [], "class_ok": False,
                "reason": f"未在脂质注册表中找到“{raw}”",
            }
        class_ok = True
        reason = None
        if expected_class and expected_class not in item.get("classes", []):
            class_ok = False
            reason = f"“{item['canonical_name']}”属于 {'/'.join(item.get('classes', []))}，不属于 {expected_class}"
        return {
            "raw": raw,
            "known": True,
            "canonical_name": item["canonical_name"],
            "lipid_id": item["lipid_id"],
            "lipid_class": item["lipid_class"],
            "classes": item.get("classes", []),
            "class_ok": class_ok,
            "reason": reason,
            "aliases": item.get("aliases", []),
            "descriptor_medians": item.get("descriptor_medians", {}),
            "n_rows_any_slot": item.get("n_rows_any_slot", 0),
        }

    def descriptors_for(self, canonical_name: str) -> dict:
        item = self.by_canonical.get(_norm(canonical_name))
        if not item:
            return {}
        out = {}
        for field in ["pka", "xlogp3_aa", "molecular_weight", "tpsa", "hbd_count", "hba_count"]:
            val = item.get("descriptor_medians", {}).get(field, {}).get("value")
            if val is not None:
                out[field] = {"value": val, "source": "lipid_registry_median"}
        return out

    def list_by_class(self, class_label: str, limit: int | None = None) -> list[dict]:
        items = [x for x in self.lipids if class_label in x.get("classes", [])]
        # 按“该槽位实际使用条数”排序与展示，避免 ALC-0315 在额外组分槽显示 679 条（全槽位总数）
        items.sort(key=lambda x: (-(x.get("slot_counts") or {}).get(class_label, 0), x["canonical_name"].lower()))
        if limit:
            items = items[:limit]
        return [
            {
                "lipid_id": x["lipid_id"],
                "canonical_name": x["canonical_name"],
                "lipid_class": x["lipid_class"],
                "classes": x["classes"],
                "n_rows_any_slot": x["n_rows_any_slot"],
                "n_rows_slot": (x.get("slot_counts") or {}).get(class_label, 0),
                "aliases": x.get("aliases", []),
                "descriptor_medians": x.get("descriptor_medians", {}),
            }
            for x in items
        ]

    def as_public_dict(self) -> dict:
        out = []
        for item in self.lipids:
            desc = {}
            for f in ["pka", "xlogp3_aa", "molecular_weight", "tpsa", "hbd_count", "hba_count"]:
                v = item.get("descriptor_medians", {}).get(f, {}).get("value")
                if v is not None:
                    desc[f] = v
            out.append({
                "lipid_id": item["lipid_id"],
                "canonical_name": item["canonical_name"],
                "lipid_class": item["lipid_class"],
                "classes": item["classes"],
                "aliases": item.get("aliases", []),
                "n_rows_any_slot": item.get("n_rows_any_slot", 0),
                "descriptors": desc,
            })
        out.sort(key=lambda x: (["Ionizable", "Helper", "Sterol", "PEG-lipid", "Additional"].index(x["lipid_class"]) if x["lipid_class"] in ["Ionizable", "Helper", "Sterol", "PEG-lipid", "Additional"] else 9, -x["n_rows_any_slot"], x["canonical_name"].lower()))
        return {"registry_version": self.raw.get("registry_version"), "lipids": out}