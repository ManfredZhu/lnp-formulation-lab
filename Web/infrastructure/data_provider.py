# -*- coding: utf-8 -*-
"""权威数据只读访问层。

只读取 `最终数据/lnp_formulation_v2.csv` 与 `formulation_wide.csv`，
绝不复制、内嵌或修改数据。脚本通过 core.loader / core.wide 加载。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pandas as pd


class DataProvider:
    def __init__(self, data_csv: Path, wide_csv: Path, ml_dir: Path):
        self.data_csv = Path(data_csv)
        self.wide_csv = Path(wide_csv)
        self.ml_dir = Path(ml_dir)
        self._lock = threading.RLock()
        self._full: pd.DataFrame | None = None
        self._wide: pd.DataFrame | None = None
        self._lit_obs: dict | None = None
        self._eff_formula: dict | None = None

    def _ensure_path(self):
        ml = str(self.ml_dir)
        if ml not in sys.path:
            sys.path.insert(0, ml)

    def full(self) -> pd.DataFrame:
        if self._full is None:
            with self._lock:
                if self._full is None:
                    self._ensure_path()
                    from core.loader import load_full
                    self._full = load_full(self.data_csv)
        return self._full

    def wide(self) -> pd.DataFrame:
        if self._wide is None:
            with self._lock:
                if self._wide is None:
                    self._ensure_path()
                    from core.wide import load_wide
                    self._wide = load_wide(self.wide_csv)
        return self._wide

    def literature_observations(self) -> dict:
        """暂不做模型的效力目标：文献观察只读摘要（由 ML core 生成）。"""
        if self._lit_obs is None:
            with self._lock:
                if self._lit_obs is None:
                    self._ensure_path()
                    from core.efficacy import build_literature_observations
                    self._lit_obs = build_literature_observations(self.full())
        return self._lit_obs

    def efficacy_formula_values(self) -> dict:
        """6 个效力目标的配方级中位值（与离线效力目标同口径，只读）。"""
        if self._eff_formula is None:
            with self._lock:
                if self._eff_formula is None:
                    self._ensure_path()
                    from core.efficacy import TARGET_SPECS
                    full = self.full()
                    values = {}
                    for key, spec in TARGET_SPECS.items():
                        ycol = spec["ycol"]
                        mask = spec["filter"](full)
                        sub = full.loc[mask, ["formula_id", ycol]].copy()
                        sub[ycol] = pd.to_numeric(sub[ycol], errors="coerce")
                        sub = sub[sub[ycol].notna()]
                        values[key] = sub.groupby("formula_id")[ycol].median()
                    self._eff_formula = values
        return self._eff_formula

    def try_load(self) -> dict:
        out = {}
        try:
            self.full()
            df = self._full
            out["data"] = {"ok": True, "shape": list(df.shape), "rows": int(len(df))}
        except Exception as e:
            out["data"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        try:
            self.wide()
            out["wide"] = {"ok": True, "shape": list(self._wide.shape)}
        except Exception as e:
            out["wide"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        return out