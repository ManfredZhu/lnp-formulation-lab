# -*- coding: utf-8 -*-
"""配方输入字段约束（Web B 组设计期输入）。"""
from __future__ import annotations

from modules.registries.lipid import SLOT_CLASS, SLOT_FIELDS

NUMERIC_RULES = {
    "ionizable_lipid_mol_pct": (0.0, 100.0),
    "helper_lipid_mol_pct": (0.0, 100.0),
    "sterol_mol_pct": (0.0, 100.0),
    "peg_lipid_mol_pct": (0.0, 100.0),
    "extra_lipid_mol_pct": (0.0, 100.0),
    "pka": (0.0, 14.0),
    "xlogp3_aa": (-10.0, 40.0),
    "molecular_weight": (50.0, 5000.0),
    "tpsa": (0.0, 1000.0),
    "hbd_count": (0.0, 50.0),
    "hba_count": (0.0, 50.0),
    "buffer_ph": (0.0, 14.0),
    "np_ratio": (0.0, 100.0),
    "flow_rate_ratio": (0.0, 1000.0),
    "total_flow_rate": (0.0, 10000.0),
    "total_lipid_conc_mm": (0.0, 1000.0),
}
INTEGER_FIELDS = {"hbd_count", "hba_count"}
CATEGORICAL_FIELDS = {
    "ionizable_lipid", "helper_lipid", "sterol", "peg_lipid", "extra_lipid",
    "mixing_method", "mrna_payload", "nucleoside_modification",
}
DESCRIPTOR_FIELDS = ["pka", "xlogp3_aa", "molecular_weight", "tpsa", "hbd_count", "hba_count"]
MOL_FIELDS = [SLOT_FIELDS[s][1] for s in ["ionizable", "helper", "sterol", "peg", "extra"]]
CORE_SLOTS = ["ionizable", "helper", "sterol", "peg"]
GROUP_KEYS = ("composition", "properties", "process", "payload")
PROCESS_FIELDS = [
    "total_lipid_conc_mm", "buffer_ph", "np_ratio", "flow_rate_ratio",
    "total_flow_rate", "mixing_method", "mrna_payload", "nucleoside_modification",
]