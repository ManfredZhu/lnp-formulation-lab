/* Evidence — tab navigation + lazy OOF scatter plots (ECharts local bundle) */
(function () {
  "use strict";
  const { apiRequest, fmtNumber, escapeHtml } = window.LNP;
  const tabs = Array.prototype.slice.call(document.querySelectorAll("[data-evidence-tab]"));
  const panels = Array.prototype.slice.call(document.querySelectorAll("[data-evidence-panel]"));
  if (!tabs.length || !panels.length) return;

  const charts = Array.prototype.slice.call(document.querySelectorAll(".oof-chart"));
  const instances = [];
  let chartsStarted = false;

  const TARGET_SHORT = {
    "phys:size_nm": "粒径",
    "phys:pdi": "PDI",
    "phys:ee_pct": "包封率",
    "phys:zeta_potential_mv": "Zeta 电位",
    "efficacy:in_vitro": "体外表达",
    "efficacy:im": "肌注表达",
    "efficacy:iv": "静脉表达",
    "efficacy:silencing_in_vitro": "体外沉默",
    "efficacy:functional_humoral": "体液免疫",
    "efficacy:functional_cellular": "细胞免疫",
    "rlu:in_vitro": "体外表达",
    "rlu:im": "肌注表达",
    "rlu:iv": "静脉表达",
    "family:silencing": "体外沉默",
    "family:functional#humoral": "体液免疫",
    "family:functional#cellular": "细胞免疫"
  };

  /* ---- 图表导出（图片 + 该图对应的 CSV 数据） ---- */
  const CHART_PAYLOADS = {};
  function safeFileName(name) {
    return String(name || "chart").replace(/[\\/:*?"<>|\s]+/g, "_").replace(/^_+|_+$/g, "") || "chart";
  }
  function csvCell(v) {
    if (v === null || v === undefined) return "";
    const str = String(v);
    return /[",\n\r]/.test(str) ? '"' + str.replace(/"/g, '""') + '"' : str;
  }
  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }
  function setChartExportReady(id, ready) {
    Array.prototype.slice.call(document.querySelectorAll('[data-export-png="' + id + '"], [data-export-csv="' + id + '"]')).forEach(function (btn) {
      btn.disabled = !ready;
    });
  }
  function registerChartData(id, baseName, columns, rows) {
    const ok = !!(columns && columns.length && rows && rows.length);
    if (ok) {
      CHART_PAYLOADS[id] = { id: safeFileName(id), baseName: safeFileName(baseName), columns: columns, rows: rows };
    } else {
      delete CHART_PAYLOADS[id];
    }
    setChartExportReady(id, ok);
    return ok;
  }
  function exportChartPng(id) {
    const el = document.getElementById(id);
    if (!el || !window.echarts) return;
    const chart = window.echarts.getInstanceByDom(el);
    if (!chart) return;
    let dataUrl;
    try {
      dataUrl = chart.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#FFFFFF" });
    } catch (e) { return; }
    if (!dataUrl || dataUrl.indexOf(",") < 0) return;
    const payload = CHART_PAYLOADS[id];
    const filename = "lnp_" + safeFileName(payload ? payload.id : id) + ".png";
    try {
      const bin = window.atob(dataUrl.split(",")[1] || "");
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      downloadBlob(new Blob([bytes], { type: "image/png" }), filename);
    } catch (e) { /* ignore */ }
  }
  function exportChartCsv(id) {
    const payload = CHART_PAYLOADS[id];
    if (!payload) return;
    const lines = [payload.columns.map(csvCell).join(",")]
      .concat(payload.rows.map(function (row) { return row.map(csvCell).join(","); }));
    downloadBlob(new Blob(["\uFEFF" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" }), "lnp_" + safeFileName(payload ? payload.id : "chart") + ".csv");
  }

  function activate(name, opts) {
    opts = opts || {};
    let target = name;
    if (!panels.some(function (p) { return p.getAttribute("data-evidence-panel") === target; })) target = "overview";
    tabs.forEach(function (t) {
      const on = t.getAttribute("data-evidence-tab") === target;
      t.classList.toggle("is-active", on);
      t.setAttribute("aria-selected", on ? "true" : "false");
    });
    panels.forEach(function (p) {
      const on = p.getAttribute("data-evidence-panel") === target;
      p.hidden = !on;
      p.classList.toggle("is-active", on);
    });
    if (opts.updateHash !== false) {
      const next = target === "overview" ? window.location.pathname + window.location.search : "#" + target;
      if (window.location.pathname + window.location.search + window.location.hash !== next) {
        window.history.replaceState(null, "", next);
      }
    }
    if (target === "models") {
      window.requestAnimationFrame(function () { initCharts(); });
    }
    if (target === "algorithms") {
      window.requestAnimationFrame(function () { initComparison(); });
    }
  }

  function renderChart(el, data) {
    const trueVals = (data.true || []).map(Number);
    const predVals = (data.pred || []).map(Number);
    const pairs = [];
    for (let i = 0; i < Math.min(trueVals.length, predVals.length); i++) {
      if (Number.isFinite(trueVals[i]) && Number.isFinite(predVals[i])) pairs.push([trueVals[i], predVals[i]]);
    }
    if (!pairs.length) {
      el.innerHTML = '<p class="muted" style="padding:16px">无可用 OOF 数据。</p>';
      if (el.id) { delete CHART_PAYLOADS[el.id]; setChartExportReady(el.id, false); }
      return;
    }
    const all = trueVals.concat(predVals).filter(Number.isFinite);
    let lo = Math.min.apply(null, all);
    let hi = Math.max.apply(null, all);
    if (lo === hi) { lo -= 1; hi += 1; }
    const rough = (hi - lo) / 5;
    const mag = Math.pow(10, Math.floor(Math.log10(rough)));
    const norm = rough / mag;
    const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag;
    lo = Math.floor(lo / step) * step;
    hi = Math.ceil(hi / step) * step;
    const axisFmt = function (v) { return String(Number(Number(v).toPrecision(6))); };
    if (!window.echarts) {
      el.innerHTML = '<p class="muted" style="padding:16px">图表库未加载，无法绘制 OOF 图。</p>';
      if (el.id) { delete CHART_PAYLOADS[el.id]; setChartExportReady(el.id, false); }
      return;
    }
    const chart = window.echarts.init(el, null, { renderer: "canvas" });
    chart.setOption({
      animation: false,
      grid: { left: 48, right: 14, top: 14, bottom: 38 },
      tooltip: {
        trigger: "item",
        formatter: function (p) {
          if (p.seriesName === "identity") return "";
          return "观察值：" + fmtNumber(p.value[0], 3) + "<br>OOF 预测：" + fmtNumber(p.value[1], 3);
        }
      },
      xAxis: {
        type: "value", min: lo, max: hi, name: "观察值", nameLocation: "middle", nameGap: 24,
        nameTextStyle: { fontSize: 12, color: "#5B6961" },
        axisLabel: { fontSize: 12, color: "#5B6961", formatter: axisFmt }, splitLine: { lineStyle: { color: "#E6EAE4" } }
      },
      yAxis: {
        type: "value", min: lo, max: hi, name: "预测值", nameLocation: "middle", nameGap: 34,
        nameTextStyle: { fontSize: 12, color: "#5B6961" },
        axisLabel: { fontSize: 12, color: "#5B6961", formatter: axisFmt }, splitLine: { lineStyle: { color: "#E6EAE4" } }
      },
      series: [
        {
          name: "identity",
          type: "line",
          data: [[lo, lo], [hi, hi]],
          symbol: "none",
          lineStyle: { color: "#BCC6BD", type: "dashed", width: 1 },
          silent: true
        },
        {
          name: "OOF",
          type: "scatter",
          data: pairs,
          symbolSize: 5,
          itemStyle: { color: "#14503F", opacity: 0.55 }
        }
      ]
    });
    instances.push(chart);
    if (el.id) {
      const targetKey = el.getAttribute("data-oof-target") || "";
      registerChartData(el.id, "模型表现_" + (TARGET_SHORT[targetKey] || targetKey || "目标") + "_OOF",
        ["序号", "观察值", "预测值"],
        pairs.map(function (p, i) { return [i + 1, p[0], p[1]]; }));
    }
  }

  function initCharts() {
    if (chartsStarted) return;
    chartsStarted = true;
    if (!charts.length) return;
    if (!window.echarts) {
      charts.forEach(function (el) { el.innerHTML = '<p class="muted" style="padding:16px">图表库未加载，无法绘制 OOF 图。</p>'; });
      return;
    }
    charts.forEach(async function (el) {
      const target = el.getAttribute("data-oof-target");
      if (!target) return;
      try {
        const kind = el.getAttribute("data-oof-kind") || "formal";
        const base = kind === "exploratory"
          ? "/api/v1/evidence/exploratory-oof/"
          : "/api/v1/evidence/oof/";
        const res = await apiRequest(base + encodeURIComponent(target));
        renderChart(el, res.data || {});
      } catch (err) {
        el.innerHTML = '<p class="muted" style="padding:16px">OOF 数据加载失败：' + escapeHtml(err.message) + '</p>';
      }
    });
  }


  /* ------------------------------------------------------------------
   * 算法对比（Phase 1）：离线指标与 OOF 诊断
   * ------------------------------------------------------------------ */
  const TARGET_ORDER = [
    "phys:size_nm", "phys:pdi", "phys:ee_pct", "phys:zeta_potential_mv",
    "efficacy:in_vitro", "efficacy:im", "efficacy:iv",
    "efficacy:silencing_in_vitro", "efficacy:functional_humoral", "efficacy:functional_cellular"
  ];
  const cmp = {
    started: false,
    loading: false,
    index: null,
    targetKey: null,
    task: null,
    detail: null,
    selectedAlgo: null,
    curveMode: "roc",
    chartIds: [
      "comparison-primary-chart", "comparison-fold-chart", "comparison-secondary-chart",
      "comparison-third-chart", "comparison-bubble-chart", "comparison-curves-chart",
      "comparison-fi-chart", "comparison-oof-chart", "comparison-pr-chart",
      "comparison-confusion-chart", "comparison-residual-chart"
    ]
  };

  function cmpNum(v, d) {
    if (v === null || v === undefined || v === "" || !Number.isFinite(Number(v))) return "—";
    return Number(v).toFixed(d === undefined ? 3 : d);
  }
  function cmpAlgoLabel(a) { return (a && (a.label || a.algo)) || "—"; }
  function cmpMetric(a, key) {
    const v = a && a.metrics ? a.metrics[key] : null;
    return (v === null || v === undefined || !Number.isFinite(Number(v))) ? null : Number(v);
  }
  function cmpCurveData(yRaw, probaRaw) {
    const y = (yRaw || []).map(Number);
    const proba = (probaRaw || []).map(Number);
    if (!y.length || y.length !== proba.length) return null;
    const pos = y.reduce(function (s, v) { return s + (v === 1 ? 1 : 0); }, 0);
    const neg = y.length - pos;
    if (!pos || !neg) return null;
    const idx = proba.map(function (_, i) { return i; }).sort(function (i, j) { return proba[j] - proba[i]; });
    const roc = [[0, 0]], pr = [[0, 1]];
    let tp = 0, fp = 0;
    for (let k = 0; k < idx.length; k++) {
      const i = idx[k];
      if (y[i] === 1) tp++; else fp++;
      const fpr = fp / neg, tpr = tp / pos;
      const precision = tp / (tp + fp), recall = tp / pos;
      if (k === idx.length - 1 || proba[idx[k + 1]] !== proba[i]) {
        roc.push([fpr, tpr]);
        pr.push([recall, precision]);
      }
    }
    return { roc: roc, pr: pr, pos: pos, neg: neg, posRate: pos / y.length };
  }
  function cmpShortAlgo(name) {
    const map = {
      "random_forest": "RF", "xgboost": "XGB", "lightgbm": "LGBM", "catboost": "CatBoost",
      "sklearn_gbdt": "GBDT", "extra_trees": "ExtraTrees", "adaboost": "AdaBoost",
      "decision_tree": "Tree", "svm": "SVM", "knn": "KNN", "naive_bayes": "NB",
      "symbolic": "Symbolic", "logreg": "Logistic", "mlp": "MLP"
    };
    return map[name] || name;
  }
  function cmpClearChart(id) {
    const el = document.getElementById(id);
    if (!el) return;
    if (window.echarts) {
      const inst = window.echarts.getInstanceByDom(el);
      if (inst) { try { inst.dispose(); } catch (e) { /* ignore */ } }
    }
    try { el.removeAttribute("_echarts_instance_"); } catch (e) { /* ignore */ }
    el.innerHTML = "";
  }
  function cmpShowNoChart(id, text) {
    const el = document.getElementById(id);
    if (el) {
      cmpClearChart(id);
      el.innerHTML = '<p class="muted comparison-chart-empty">' + escapeHtml(text || "无可用数据") + '</p>';
    }
    delete CHART_PAYLOADS[id];
    setChartExportReady(id, false);
  }
  function cmpCsvVal(v) {
    return (v === null || v === undefined || !Number.isFinite(Number(v))) ? "" : Number(v);
  }
  function cmpFilePrefix(extra, d) {
    const detail = d || cmp.detail || {};
    const target = TARGET_SHORT[cmp.targetKey] || cmp.targetKey || "目标";
    const task = (detail.task || cmp.task) === "classification" ? "分类" : "回归";
    return "算法对比_" + target + "_" + task + (extra ? "_" + extra : "");
  }
  function cmpChart(id, option) {
    const el = document.getElementById(id);
    if (!el) return null;
    if (!window.echarts) {
      el.innerHTML = '<p class="muted comparison-chart-empty">图表库未加载</p>';
      return null;
    }
    let chart = window.echarts.getInstanceByDom(el);
    if (chart && ((chart.isDisposed && chart.isDisposed()) || !el.querySelector("canvas"))) {
      try { chart.dispose(); } catch (e) { /* ignore */ }
      chart = null;
      try { el.removeAttribute("_echarts_instance_"); } catch (e) { /* ignore */ }
    }
    if (!chart) chart = window.echarts.init(el, null, { renderer: "canvas" });
    chart.setOption(option, true);
    if (instances.indexOf(chart) < 0) instances.push(chart);
    window.requestAnimationFrame(function () { try { chart.resize(); } catch (e) { /* ignore */ } });
    return chart;
  }
  function cmpBoxStats(vals) {
    const a = vals.filter(function (v) { return v !== null && v !== undefined && Number.isFinite(Number(v)); })
      .map(Number).sort(function (x, y) { return x - y; });
    if (!a.length) return null;
    function q(p) {
      const idx = (a.length - 1) * p;
      const lo = Math.floor(idx), hi = Math.ceil(idx);
      return a[lo] + (a[hi] - a[lo]) * (idx - lo);
    }
    const mean = a.reduce(function (s, v) { return s + v; }, 0) / a.length;
    const std = Math.sqrt(a.reduce(function (s, v) { return s + (v - mean) * (v - mean); }, 0) / a.length);
    return { min: a[0], q1: q(0.25), median: q(0.5), q3: q(0.75), max: a[a.length - 1], mean: mean, std: std, n: a.length };
  }
  function cmpAxisFloor(vals, mult) {
    const st = cmpBoxStats(vals);
    if (!st) return null;
    const iqr = st.q3 - st.q1;
    if (iqr <= 0) return st.min;
    return st.q1 - (mult || 3) * iqr;
  }
  function cmpAxisCap(vals, mult) {
    const st = cmpBoxStats(vals);
    if (!st) return null;
    const iqr = st.q3 - st.q1;
    if (iqr <= 0) return st.max;
    return Math.max(st.q3 * 1.05, st.q3 + (mult || 3) * iqr);
  }
  function cmpRenderKpis(d) {
    const algos = d.algorithms || [];
    const best = algos[0];
    const primary = d.ranking_metric === "r2" ? "R²" : "ROC-AUC";
    const bestVal = best ? cmpMetric(best, d.ranking_metric) : null;
    const foldMean = best ? (best.metrics || {}).fold_primary_mean : null;
    const foldStd = best ? (best.metrics || {}).fold_primary_std : null;
    const cv = d.cv || {};
    const ts = d.target_summary || {};
    const isFormula = !!(cv.aggregation || cv.n_readouts);
    let dist = "—";
    if (d.task === "regression") {
      dist = "中位数 " + cmpNum(ts.median, 3) + " · 标准差 " + cmpNum(ts.std, 3);
    } else {
      dist = "阈值 " + cmpNum(ts.threshold, 3) + " · 高/低 " + (ts.n_pos == null ? "—" : ts.n_pos) + "/" + (ts.n_neg == null ? "—" : ts.n_neg);
    }
    const items = [
      { label: "主指标最佳（合并 OOF）", value: best ? cmpAlgoLabel(best) : "—", sub: best ? primary + " = " + cmpNum(bestVal, 3) : "" },
      { label: "算法覆盖", value: algos.length + " 个", sub: (d.failed_algorithms || []).length ? "另 " + (d.failed_algorithms || []).length + " 个未参与" : "全部成功完成" },
      { label: "交叉验证", value: (cv.n_splits || "—") + " 折分组",
        sub: (cv.n_rows || "—") + (isFormula ? " 个配方" : " 行") + " · " + (cv.n_groups || "—") + " 篇文献" +
          (isFormula && cv.n_readouts ? " · 原始读数 " + cv.n_readouts + " 条" : "") },
      { label: "首选算法折间波动", value: foldStd == null ? "—" : "±" + cmpNum(foldStd, 3), sub: foldMean == null ? "" : "逐折 " + primary + " 均值 " + cmpNum(foldMean, 3) + " · " + (d.task === "regression" ? "目标中位 " + cmpNum(ts.median, 3) : "中位数二分") }
    ];
    var kpiIcons = [
      ["tone-green", '<path d="M8 4.5h8v4.2a4 4 0 0 1-8 0V4.5Z"/><path d="M8 6.2H5.2v1.4A2.8 2.8 0 0 0 8 10.4M16 6.2h2.8v1.4A2.8 2.8 0 0 1 16 10.4M12 12.8v3.4M8.6 19.3h6.8M10.2 16.2h3.6"/>'],
      ["tone-teal", '<path d="M4 4v16h16"/><path d="M7.5 16.5v-4.2M11.7 16.5V8.2M15.9 16.5v-6.4"/>'],
      ["tone-amber", '<rect x="4" y="4" width="6.4" height="6.4" rx="1"/><rect x="13.6" y="4" width="6.4" height="6.4" rx="1"/><rect x="4" y="13.6" width="6.4" height="6.4" rx="1"/><rect x="13.6" y="13.6" width="6.4" height="6.4" rx="1"/>'],
      ["tone-violet", '<path d="M4 4v16h16"/><path d="m6.5 15 4-4.5 3.2 2.6 5-6"/>']
    ];
    document.getElementById("comparison-kpis").innerHTML = items.map(function (it, idx) {
      var ic = kpiIcons[idx] || kpiIcons[0];
      var ico = '<span class="comparison-kpi-icon ' + ic[0] + '" aria-hidden="true"><svg class="ui-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + ic[1] + '</svg></span>';
      return '<div class="comparison-kpi"><div class="comparison-kpi-top">' + ico + '<span class="comparison-kpi-label">' + escapeHtml(it.label) +
        '</span></div><strong>' + escapeHtml(it.value) + '</strong><span class="comparison-kpi-sub">' + escapeHtml(it.sub) + '</span></div>';
    }).join("");
  }

  function cmpRenderPrimary(d) {
    const algos = (d.algorithms || []).slice().sort(function (a, b) {
      const va = cmpMetric(a, d.ranking_metric), vb = cmpMetric(b, d.ranking_metric);
      if (va === null && vb === null) return 0;
      if (va === null) return 1;
      if (vb === null) return -1;
      return vb - va;
    });
    const el = document.getElementById("comparison-primary-chart");
    if (!el) return;
    el.style.height = Math.max(280, algos.length * 27 + 70) + "px";
    const labels = algos.map(cmpAlgoLabel);
    const isR2 = d.ranking_metric === "r2";
    const rawVals = algos.map(function (a) {
      const v = cmpMetric(a, d.ranking_metric);
      return v === null ? 0 : Number(v);
    });
    let axisMin = null, axisMax = null, clipped = false;
    if (isR2) {
      const lo0 = cmpAxisFloor(rawVals, 3);
      const valid = rawVals.filter(function (v) { return v !== null && Number.isFinite(Number(v)); });
      if (valid.length && lo0 !== null && Math.min.apply(null, valid) < lo0) {
        axisMin = lo0;
        clipped = true;
      }
      const st = cmpBoxStats(rawVals);
      if (st) axisMax = st.max > 0 ? st.max + Math.max(0.05, (axisMin === null ? st.max - st.min : st.max - axisMin) * 0.08) : 0.05;
    } else {
      const st = cmpBoxStats(rawVals);
      axisMax = Math.min(1, Math.max(0.56, (st ? st.max : 0.5) + 0.05));
    }
    const vals = rawVals.map(function (v) { return axisMin === null ? v : Math.max(v, axisMin); });
    const title = isR2 ? "主指标排名 · 回归 R²（越高越好）" : "主指标排名 · 分类 ROC-AUC（越高越好）";
    const primaryMetricLabel = isR2 ? "R²" : (d.ranking_metric === "auc" ? "ROC-AUC" : String(d.ranking_metric || "主指标"));
    registerChartData("comparison-primary-chart", cmpFilePrefix("主指标排名", d),
      ["排名", "算法", primaryMetricLabel],
      algos.map(function (a, i) { return [i + 1, cmpAlgoLabel(a), cmpCsvVal(cmpMetric(a, d.ranking_metric))]; }));
    document.getElementById("comparison-primary-title").textContent = title;
    document.getElementById("comparison-primary-sub").textContent = isR2
      ? ("0 以下表示不如直接用目标均值" + (clipped ? " · 极端负值在左端截断显示，柱端标注真实 R²" : ""))
      : "0.5 为随机猜测基线";
    const seriesData = vals.map(function (v, i) {
      const actual = rawVals[i];
      const isClipped = axisMin !== null && actual < axisMin;
      return {
        value: v,
        actual: actual,
        clipped: isClipped,
        itemStyle: { color: actual < (isR2 ? 0 : 0.5) ? "#9AA8A0" : "#14503F", borderRadius: actual >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4] }
      };
    });
    cmpChart("comparison-primary-chart", {
      animation: false,
      grid: { left: 108, right: clipped ? 84 : 58, top: 12, bottom: 34 },
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, formatter: function (ps) {
        const p = ps[0];
        const actual = p.data && p.data.actual != null ? p.data.actual : p.value;
        return escapeHtml(labels[p.dataIndex]) + "：" + cmpNum(actual, 4) + (p.data && p.data.clipped ? "（超出显示范围）" : "");
      } },
      xAxis: { type: "value", min: axisMin === null ? undefined : axisMin, max: axisMax === null ? undefined : axisMax, axisLabel: { fontSize: 11, color: "#5B6961", formatter: function (v) { return Math.abs(v) >= 10 ? Number(v).toFixed(0) : Number(v).toFixed(2); } }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
      yAxis: { type: "category", inverse: true, data: labels, axisLabel: { fontSize: 11, color: "#2F3D35", width: 96, overflow: "truncate" }, axisTick: { show: false } },
      series: [{ type: "bar", data: seriesData, barMaxWidth: 16, label: { show: true, position: "right", fontSize: 10, color: "#5B6961", formatter: function (p) {
        const actual = p.data && p.data.actual != null ? p.data.actual : p.value;
        const txt = cmpNum(actual, 3);
        return p.data && p.data.clipped ? "↙ " + txt : txt;
      } }, markLine: { silent: true, symbol: "none", lineStyle: { color: "#C8D2CA", type: "dashed" }, data: [{ xAxis: isR2 ? 0 : 0.5, label: { formatter: isR2 ? "0" : "0.5", fontSize: 9, color: "#8A958D" } }] } }]
    });
  }

  function cmpRenderFold(d) {
    const algos = d.algorithms || [];
    const rows = [], rawStats = [], allFolds = [];
    algos.forEach(function (a) {
      const vals = (a.fold_metrics || []).map(function (m) { return m[d.ranking_metric]; });
      const st = cmpBoxStats(vals);
      if (!st) return;
      rows.push(cmpAlgoLabel(a));
      rawStats.push(st);
      vals.forEach(function (v) { if (v !== null && v !== undefined && Number.isFinite(Number(v))) allFolds.push(Number(v)); });
    });
    if (!rows.length) { cmpShowNoChart("comparison-fold-chart", "暂无逐折指标"); return; }
    const isR2 = d.ranking_metric === "r2";
    let axisMin = null, clipped = false;
    if (isR2) {
      const lo0 = cmpAxisFloor(allFolds, 3);
      if (lo0 !== null && Math.min.apply(null, allFolds) < lo0) { axisMin = lo0; clipped = true; }
    }
    function cut(v) { return axisMin === null ? v : Math.max(v, axisMin); }
    const boxData = rawStats.map(function (st) {
      return [cut(st.min), cut(st.q1), cut(st.median), cut(st.q3), cut(st.max)];
    });
    const subEl = document.getElementById("comparison-fold-sub");
    if (subEl) subEl.textContent = "每折" + (isR2 ? " R²" : " AUC") + "分布，箱体越短越稳定" + (clipped ? " · 极端低值截断，悬停看真实范围" : "");
    const foldMetricLabel = isR2 ? "R²" : (d.ranking_metric === "auc" ? "ROC-AUC" : String(d.ranking_metric || "主指标"));
    const foldRows = [];
    algos.forEach(function (a) {
      (a.fold_metrics || []).forEach(function (m, idx) {
        const v = m[d.ranking_metric];
        if (v !== null && v !== undefined && Number.isFinite(Number(v))) {
          foldRows.push([cmpAlgoLabel(a), m.fold != null ? m.fold : idx + 1, Number(v)]);
        }
      });
    });
    registerChartData("comparison-fold-chart", cmpFilePrefix("逐折稳定性", d),
      ["算法", "折", foldMetricLabel], foldRows);
    const el = document.getElementById("comparison-fold-chart");
    el.style.height = Math.max(240, rows.length * 24 + 60) + "px";
    cmpChart("comparison-fold-chart", {
      animation: false,
      grid: { left: 108, right: 20, top: 12, bottom: 34 },
      tooltip: { trigger: "item", formatter: function (p) {
        const i = p.dataIndex, s = rawStats[i];
        return escapeHtml(rows[i]) + "<br>中位 " + cmpNum(s.median, 3) + " · 均值 " + cmpNum(s.mean, 3) +
          "<br>范围 " + cmpNum(s.min, 3) + " ~ " + cmpNum(s.max, 3) + " · 标准差 " + cmpNum(s.std, 3) +
          (axisMin !== null && s.min < axisMin ? "<br>图中下端已截断" : "");
      } },
      xAxis: { type: "value", min: axisMin === null ? undefined : axisMin, axisLabel: { fontSize: 11, color: "#5B6961", formatter: function (v) { return Math.abs(v) >= 10 ? Number(v).toFixed(0) : Number(v).toFixed(2); } }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
      yAxis: { type: "category", inverse: true, data: rows, axisLabel: { fontSize: 11, color: "#2F3D35", width: 96, overflow: "truncate" }, axisTick: { show: false } },
      series: [{ type: "boxplot", data: boxData, itemStyle: { color: "#DDE9E2", borderColor: "#14503F", borderWidth: 1.2 }, boxWidth: [8, 18] }]
    });
  }

  function cmpRenderSecondary(d) {
    const algos = d.algorithms || [];
    if (d.task === "regression") {
      document.getElementById("comparison-secondary-title").textContent = "相关性指标对比";
      document.getElementById("comparison-secondary-sub").textContent = "Pearson r / Spearman ρ（越接近 1 越好）";
      const rows = algos.map(cmpAlgoLabel);
      const pear = algos.map(function (a) { const v = cmpMetric(a, "pearson_r"); return v === null ? 0 : v; });
      const spear = algos.map(function (a) { const v = cmpMetric(a, "spearman_rho"); return v === null ? 0 : v; });
      registerChartData("comparison-secondary-chart", cmpFilePrefix("相关性指标", d),
        ["算法", "Pearson r", "Spearman ρ"],
        algos.map(function (a) {
          return [cmpAlgoLabel(a), cmpCsvVal(cmpMetric(a, "pearson_r")), cmpCsvVal(cmpMetric(a, "spearman_rho"))];
        }));
      const el = document.getElementById("comparison-secondary-chart");
      el.style.height = Math.max(260, algos.length * 28 + 60) + "px";
      cmpChart("comparison-secondary-chart", {
        animation: false,
        legend: { top: 0, textStyle: { fontSize: 11, color: "#5B6961" } },
        grid: { left: 108, right: 20, top: 30, bottom: 30 },
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
        xAxis: { type: "value", min: -1, max: 1, axisLabel: { fontSize: 10, color: "#5B6961" }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
        yAxis: { type: "category", inverse: true, data: rows, axisLabel: { fontSize: 11, color: "#2F3D35", width: 96, overflow: "truncate" }, axisTick: { show: false } },
        series: [
          { name: "Pearson r", type: "bar", data: pear, barMaxWidth: 9, itemStyle: { color: "#14503F" } },
          { name: "Spearman ρ", type: "bar", data: spear, barMaxWidth: 9, itemStyle: { color: "#B9CFC1" } }
        ]
      });
    } else {
      document.getElementById("comparison-secondary-title").textContent = "分类指标热力图";
      document.getElementById("comparison-secondary-sub").textContent = "AUC / AP / F1 / 平衡准确率 / MCC（越接近 1 越好）";
      const metricDefs = [
        ["auc", "AUC"], ["ap", "AP"], ["f1", "F1"], ["balanced_acc", "平衡准确率"], ["mcc", "MCC"]
      ];
      const rows = algos.map(cmpAlgoLabel);
      const data = [];
      algos.forEach(function (a, y) {
        metricDefs.forEach(function (md, x) {
          const v = cmpMetric(a, md[0]);
          if (v !== null) data.push([x, y, Number(v.toFixed(4))]);
        });
      });
      registerChartData("comparison-secondary-chart", cmpFilePrefix("分类指标", d),
        ["算法", "AUC", "AP", "F1", "平衡准确率", "MCC"],
        algos.map(function (a) {
          return [cmpAlgoLabel(a), cmpCsvVal(cmpMetric(a, "auc")), cmpCsvVal(cmpMetric(a, "ap")),
            cmpCsvVal(cmpMetric(a, "f1")), cmpCsvVal(cmpMetric(a, "balanced_acc")), cmpCsvVal(cmpMetric(a, "mcc"))];
        }));
      const el = document.getElementById("comparison-secondary-chart");
      el.style.height = Math.max(280, algos.length * 25 + 88) + "px";
      const dataMin = data.length ? Math.min.apply(null, data.map(function (x) { return x[2]; })) : 0;
      cmpChart("comparison-secondary-chart", {
        animation: false,
        grid: { left: 108, right: 18, top: 12, bottom: 72 },
        tooltip: { position: "top", formatter: function (p) {
          return escapeHtml(rows[p.value[1]]) + "<br>" + escapeHtml(metricDefs[p.value[0]][1]) + "：" + cmpNum(p.value[2], 3);
        } },
        xAxis: { type: "category", data: metricDefs.map(function (m) { return m[1]; }), axisLabel: { fontSize: 10, color: "#5B6961", interval: 0 }, splitArea: { show: true } },
        yAxis: { type: "category", inverse: true, data: rows, axisLabel: { fontSize: 11, color: "#2F3D35", width: 96, overflow: "truncate" }, splitArea: { show: true } },
        visualMap: { min: Math.min(0, Math.floor(dataMin * 10) / 10), max: 1, calculable: false, orient: "horizontal", left: "center", bottom: 4, itemWidth: 10, itemHeight: 70, textStyle: { fontSize: 10, color: "#5B6961" }, inRange: { color: ["#F2F4F0", "#B9CFC1", "#4E8A72", "#14503F"] } },
        series: [{ type: "heatmap", data: data, label: { show: true, fontSize: 9, color: "#1F2E26", formatter: function (p) { return cmpNum(p.value[2], 2); } }, itemStyle: { borderColor: "#FFFFFF", borderWidth: 1 } }]
      });
    }
  }

  function cmpRenderThird(d) {
    const algos = d.algorithms || [];
    if (d.task === "regression") {
      const rows = algos.map(cmpAlgoLabel);
      const rawRmse = algos.map(function (a) { const v = cmpMetric(a, "rmse"); return v === null ? 0 : Number(v); });
      const rawMae = algos.map(function (a) { const v = cmpMetric(a, "mae"); return v === null ? 0 : Number(v); });
      const cap0 = cmpAxisCap(rawRmse.concat(rawMae), 3);
      const rawAll = rawRmse.concat(rawMae);
      const cap = cap0 !== null && Math.max.apply(null, rawAll) > cap0 ? cap0 : null;
      function errData(raw) {
        return raw.map(function (v) {
          const clipped = cap !== null && v > cap;
          return { value: clipped ? cap : v, actual: v, clipped: clipped };
        });
      }
      const rmse = errData(rawRmse), mae = errData(rawMae);
      document.getElementById("comparison-third-title").textContent = "误差指标对比";
      document.getElementById("comparison-third-sub").textContent = "RMSE / MAE（越低越好，单位同目标）" + (cap === null ? "" : " · 极端高值截断，柱端标注真实值");
      registerChartData("comparison-third-chart", cmpFilePrefix("误差指标对比", d),
        ["算法", "RMSE", "MAE"],
        algos.map(function (a) { return [cmpAlgoLabel(a), cmpCsvVal(cmpMetric(a, "rmse")), cmpCsvVal(cmpMetric(a, "mae"))]; }));
      const el = document.getElementById("comparison-third-chart");
      el.style.height = Math.max(260, algos.length * 26 + 62) + "px";
      cmpChart("comparison-third-chart", {
        animation: false,
        legend: { top: 0, textStyle: { fontSize: 11, color: "#5B6961" } },
        grid: { left: 108, right: cap === null ? 20 : 74, top: 30, bottom: 30 },
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, formatter: function (ps) {
          return ps.map(function (p) { const v = p.data && p.data.actual != null ? p.data.actual : p.value; return p.marker + escapeHtml(p.seriesName) + "：" + cmpNum(v, 3); }).join("<br>");
        } },
        xAxis: { type: "value", max: cap === null ? undefined : cap * 1.02, axisLabel: { fontSize: 10, color: "#5B6961", formatter: function (v) { return Number(v).toFixed(1); } }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
        yAxis: { type: "category", inverse: true, data: rows, axisLabel: { fontSize: 11, color: "#2F3D35", width: 96, overflow: "truncate" }, axisTick: { show: false } },
        series: [
          { name: "RMSE", type: "bar", data: rmse, barMaxWidth: 9, itemStyle: { color: "#7C6F5A" }, label: { show: true, position: "right", fontSize: 9, color: "#7C6F5A", formatter: function (p) { return p.data && p.data.clipped ? "↔ " + cmpNum(p.data.actual, 3) : ""; } } },
          { name: "MAE", type: "bar", data: mae, barMaxWidth: 9, itemStyle: { color: "#C9B79A" }, label: { show: true, position: "right", fontSize: 9, color: "#7C6F5A", formatter: function (p) { return p.data && p.data.clipped ? "↔ " + cmpNum(p.data.actual, 3) : ""; } } }
        ]
      });
    } else {
      const rows = algos.map(cmpAlgoLabel);
      const rawBrier = algos.map(function (a) { const v = cmpMetric(a, "brier"); return v === null ? 0 : Number(v); });
      const rawLl = algos.map(function (a) { const v = cmpMetric(a, "log_loss"); return v === null ? 0 : Number(v); });
      const cap0 = cmpAxisCap(rawBrier.concat(rawLl), 3);
      const rawAll = rawBrier.concat(rawLl);
      const cap = cap0 !== null && Math.max.apply(null, rawAll) > cap0 ? cap0 : null;
      function probData(raw) {
        return raw.map(function (v) {
          const clipped = cap !== null && v > cap;
          return { value: clipped ? cap : v, actual: v, clipped: clipped };
        });
      }
      const brier = probData(rawBrier), ll = probData(rawLl);
      document.getElementById("comparison-third-title").textContent = "概率误差指标";
      document.getElementById("comparison-third-sub").textContent = "Brier / Log loss（越低越好）" + (cap === null ? "" : " · 极端高值截断，柱端标注真实值");
      registerChartData("comparison-third-chart", cmpFilePrefix("概率误差指标", d),
        ["算法", "Brier", "Log loss"],
        algos.map(function (a) { return [cmpAlgoLabel(a), cmpCsvVal(cmpMetric(a, "brier")), cmpCsvVal(cmpMetric(a, "log_loss"))]; }));
      const el = document.getElementById("comparison-third-chart");
      el.style.height = Math.max(260, algos.length * 26 + 62) + "px";
      cmpChart("comparison-third-chart", {
        animation: false,
        legend: { top: 0, textStyle: { fontSize: 11, color: "#5B6961" } },
        grid: { left: 108, right: cap === null ? 20 : 74, top: 30, bottom: 30 },
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, formatter: function (ps) {
          return ps.map(function (p) { const v = p.data && p.data.actual != null ? p.data.actual : p.value; return p.marker + escapeHtml(p.seriesName) + "：" + cmpNum(v, 3); }).join("<br>");
        } },
        xAxis: { type: "value", max: cap === null ? undefined : cap * 1.02, axisLabel: { fontSize: 10, color: "#5B6961", formatter: function (v) { return Number(v).toFixed(1); } }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
        yAxis: { type: "category", inverse: true, data: rows, axisLabel: { fontSize: 11, color: "#2F3D35", width: 96, overflow: "truncate" }, axisTick: { show: false } },
        series: [
          { name: "Brier", type: "bar", data: brier, barMaxWidth: 9, itemStyle: { color: "#7C6F5A" }, label: { show: true, position: "right", fontSize: 9, color: "#7C6F5A", formatter: function (p) { return p.data && p.data.clipped ? "↔ " + cmpNum(p.data.actual, 3) : ""; } } },
          { name: "Log loss", type: "bar", data: ll, barMaxWidth: 9, itemStyle: { color: "#C9B79A" }, label: { show: true, position: "right", fontSize: 9, color: "#7C6F5A", formatter: function (p) { return p.data && p.data.clipped ? "↔ " + cmpNum(p.data.actual, 3) : ""; } } }
        ]
      });
    }
  }

  function cmpRenderBubble(d) {
    const algos = d.algorithms || [];
    const isReg = d.task === "regression";
    document.getElementById("comparison-bubble-title").textContent = "指标关系";
    document.getElementById("comparison-bubble-sub").textContent = isReg
      ? "横轴 R² · 纵轴 Spearman ρ · 气泡大小 RMSE"
      : "横轴 平衡准确率 · 纵轴 AUC · 气泡大小 AP";
    const pts = [];
    let skipped = 0;
    algos.forEach(function (a) {
      let x, y, size;
      if (isReg) {
        x = cmpMetric(a, "r2"); y = cmpMetric(a, "spearman_rho"); size = cmpMetric(a, "rmse");
        if (x === null || y === null || size === null) return;
        if (x < -1) { skipped++; return; }
      } else {
        x = cmpMetric(a, "balanced_acc"); y = cmpMetric(a, "auc"); size = cmpMetric(a, "ap");
        if (x === null || y === null || size === null) return;
      }
      pts.push({ name: cmpAlgoLabel(a), value: [x, y, size], algo: a });
    });
    document.getElementById("comparison-bubble-sub").textContent = (isReg
      ? "横轴 R² · 纵轴 Spearman ρ · 气泡大小 RMSE"
      : "横轴 平衡准确率 · 纵轴 AUC · 气泡大小 AP") + (skipped ? " · R² < −1 的 " + skipped + " 个算法未绘入" : "");
    if (!pts.length) { cmpShowNoChart("comparison-bubble-chart", "暂无足够指标绘制关系图"); return; }
    registerChartData("comparison-bubble-chart", cmpFilePrefix("指标关系", d),
      isReg ? ["算法", "R²", "Spearman ρ", "RMSE"] : ["算法", "平衡准确率", "AUC", "AP"],
      pts.map(function (p) {
        return isReg ? [p.name, p.value[0], p.value[1], p.value[2]] : [p.name, p.value[0], p.value[1], p.value[2]];
      }));
    const sizes = pts.map(function (p) { return p.value[2]; });
    const smin = Math.min.apply(null, sizes), smax = Math.max.apply(null, sizes);
    function symSize(v) {
      if (smax === smin) return 16;
      return 9 + 20 * (v - smin) / (smax - smin);
    }
    const allX = pts.map(function (p) { return p.value[0]; }), allY = pts.map(function (p) { return p.value[1]; });
    function padRange(arr) {
      let lo = Math.min.apply(null, arr), hi = Math.max.apply(null, arr);
      if (lo === hi) { lo -= 0.1; hi += 0.1; }
      const pad = (hi - lo) * 0.12;
      return [lo - pad, hi + pad];
    }
    const xr = padRange(allX), yr = padRange(allY);
    cmpChart("comparison-bubble-chart", {
      animation: false,
      grid: { left: 52, right: 22, top: 22, bottom: 42 },
      tooltip: { trigger: "item", formatter: function (p) {
        const a = p.data.algo;
        if (isReg) return escapeHtml(p.data.name) + "<br>R² " + cmpNum(cmpMetric(a, "r2"), 3) + " · Spearman " + cmpNum(cmpMetric(a, "spearman_rho"), 3) + "<br>RMSE " + cmpNum(cmpMetric(a, "rmse"), 3);
        return escapeHtml(p.data.name) + "<br>AUC " + cmpNum(cmpMetric(a, "auc"), 3) + " · 平衡准确率 " + cmpNum(cmpMetric(a, "balanced_acc"), 3) + "<br>AP " + cmpNum(cmpMetric(a, "ap"), 3);
      } },
      xAxis: { type: "value", min: xr[0], max: xr[1], name: isReg ? "R²" : "平衡准确率", nameLocation: "middle", nameGap: 26, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961", formatter: function (v) { return Number(v).toFixed(2); } }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
      yAxis: { type: "value", min: yr[0], max: yr[1], name: isReg ? "Spearman ρ" : "AUC", nameLocation: "middle", nameGap: 34, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961", formatter: function (v) { return Number(v).toFixed(2); } }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
      series: [{
        type: "scatter",
        data: pts,
        symbolSize: function (v) { return symSize(v[2]); },
        itemStyle: { color: "rgba(20,80,63,0.55)", borderColor: "#14503F", borderWidth: 1 },
        label: { show: true, position: "top", fontSize: 9, color: "#2F3D35", formatter: function (p) { return cmpShortAlgo(p.data.algo.algo); } },
        labelLayout: { hideOverlap: true }
      }]
    });
  }

  function cmpSelectedAlgo(d) {
    const sel = document.getElementById("comparison-algo-select");
    const name = sel && sel.value;
    const algos = d.algorithms || [];
    for (let i = 0; i < algos.length; i++) if (algos[i].algo === name) return algos[i];
    return algos[0] || null;
  }

  const CMP_CURVE_PALETTE = ["#14503F", "#C25E3D", "#3B6FA0", "#8A6B2D", "#6B4C9A", "#2E8B8B", "#B5476B", "#5B7C3A", "#8C5A3C", "#4E6E9E", "#9A8C3D", "#7A4E7A", "#3D7A6E", "#A35C4A"];
  function cmpCurveColor(i) { return CMP_CURVE_PALETTE[i % CMP_CURVE_PALETTE.length]; }

  function cmpRenderCurves(d) {
    const card = document.getElementById("comparison-curves-card");
    if (!card) return;
    if (d.task !== "classification") {
      card.hidden = true;
      setChartExportReady("comparison-curves-chart", false);
      delete CHART_PAYLOADS["comparison-curves-chart"];
      return;
    }
    card.hidden = false;
    const mode = cmp.curveMode === "pr" ? "pr" : "roc";
    const algos = d.algorithms || [];
    const lines = [];
    let posRate = null;
    algos.forEach(function (a, idx) {
      const oof = a.oof || {};
      const cd = cmpCurveData(oof.true, oof.proba);
      if (!cd) return;
      posRate = cd.posRate;
      const isSel = a.algo === cmp.selectedAlgo;
      lines.push({
        name: cmpAlgoLabel(a), type: "line", data: mode === "pr" ? cd.pr : cd.roc,
        showSymbol: false, symbol: "none", connectNulls: false, animation: false,
        z: isSel ? 5 : 2,
        lineStyle: { color: cmpCurveColor(idx), width: isSel ? 3.0 : 1.25, opacity: isSel ? 1 : 0.72 },
        itemStyle: { color: cmpCurveColor(idx) },
        emphasis: { focus: "series", lineStyle: { width: 4.0, opacity: 1 } },
        blur: { lineStyle: { opacity: 0.12 } }
      });
    });
    document.getElementById("comparison-curves-title").textContent = "多算法 " + (mode === "pr" ? "PR" : "ROC") + " 曲线对比";
    document.getElementById("comparison-curves-sub").textContent = (mode === "pr"
      ? "全部算法的 OOF PR 叠加 · 虚线为阳性比例基准"
      : "全部算法的 OOF ROC 叠加 · 0.5 为随机基准")
      + " · 悬停图例名称可加粗对应曲线，点击图例可隐藏/显示";
    if (!lines.length) { cmpShowNoChart("comparison-curves-chart", "暂无算法导出可用概率"); return; }
    const curveRows = [];
    algos.forEach(function (a) {
      const oof = a.oof || {};
      const cd = cmpCurveData(oof.true, oof.proba);
      if (!cd) return;
      const pts = mode === "pr" ? cd.pr : cd.roc;
      pts.forEach(function (pt) { curveRows.push([cmpAlgoLabel(a), pt[0], pt[1]]); });
    });
    registerChartData("comparison-curves-chart", cmpFilePrefix(mode === "pr" ? "PR曲线" : "ROC曲线", d),
      mode === "pr" ? ["算法", "召回率 Recall", "精确率 Precision"] : ["算法", "假阳性率 FPR", "真阳性率 TPR"],
      curveRows);
    const baselineName = mode === "pr" ? "阳性比例" : "随机线";
    const baselineData = mode === "pr"
      ? [[0, posRate], [1, posRate]]
      : [[0, 0], [1, 1]];
    const xName = mode === "pr" ? "召回率 Recall" : "假阳性率 FPR";
    const yName = mode === "pr" ? "精确率 Precision" : "真阳性率 TPR";
    const chart = cmpChart("comparison-curves-chart", {
      animation: false,
      legend: { type: "scroll", top: 0, left: 0, right: 0, itemWidth: 16, itemHeight: 8, itemGap: 10, textStyle: { fontSize: 10, color: "#2F3D35" }, pageIconSize: 10, pageTextStyle: { fontSize: 10 } },
      grid: { left: 56, right: 22, top: 50, bottom: 42 },
      tooltip: { trigger: "item", confine: true, formatter: function (p) {
        if (p.seriesName === baselineName) return "";
        return p.marker + escapeHtml(p.seriesName) + "<br>" + xName + "：" + cmpNum(p.value[0], 3) + " · " + yName + "：" + cmpNum(p.value[1], 3);
      } },
      xAxis: { type: "value", min: 0, max: 1, name: xName, nameLocation: "middle", nameGap: 26, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961" }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
      yAxis: { type: "value", min: 0, max: mode === "pr" ? 1.05 : 1, name: yName, nameLocation: "middle", nameGap: 40, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961" }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
      series: [{
        name: baselineName, type: "line", data: baselineData, symbol: "none", silent: true, animation: false,
        lineStyle: { color: "#BCC6BD", type: "dashed", width: 1 }, tooltip: { show: false }
      }].concat(lines)
    });
    if (chart) {
      try {
        chart.off("mouseover");
        chart.off("mouseout");
        chart.on("mouseover", function (p) {
          if (p.componentType === "legend") {
            chart.dispatchAction({ type: "downplay" });
            chart.dispatchAction({ type: "highlight", seriesName: p.name });
          }
        });
        chart.on("mouseout", function (p) {
          if (p.componentType === "legend") chart.dispatchAction({ type: "downplay" });
        });
      } catch (e) { /* ignore */ }
    }
  }

  function cmpRenderDetailMetrics(a, d) {
    const m = a.metrics || {};
    const isReg = d.task === "regression";
    const defs = isReg
      ? [["r2", "R²", 4], ["rmse", "RMSE", 3], ["mae", "MAE", 3], ["mse", "MSE", 3], ["median_ae", "MedAE", 3], ["max_error", "最大误差", 3], ["explained_variance", "解释方差", 3], ["pearson_r", "Pearson r", 3], ["spearman_rho", "Spearman ρ", 3], ["bias", "偏倚", 3]]
      : [["auc", "ROC-AUC", 4], ["ap", "AP", 4], ["f1", "F1", 3], ["balanced_acc", "平衡准确率", 3], ["acc", "准确率", 3], ["precision", "精确率", 3], ["recall", "召回率", 3], ["specificity", "特异度", 3], ["mcc", "MCC", 3], ["cohen_kappa", "Cohen's κ", 3], ["brier", "Brier", 3], ["log_loss", "Log loss", 3]];
    function chip(label, value) {
      return '<div class="comparison-metric-chip"><span>' + escapeHtml(label) + '</span><strong>' + escapeHtml(value) + '</strong></div>';
    }
    const chips = defs.map(function (dd) { return chip(dd[1], cmpNum(m[dd[0]], dd[2])); });
    const fm = m.fold_primary_mean, fs = m.fold_primary_std;
    chips.push(chip("逐折 " + (isReg ? "R²" : "AUC"), fm === null || fm === undefined ? "—" : cmpNum(fm, 3) + (fs === null || fs === undefined ? "" : " ± " + cmpNum(fs, 3))));
    if ((a.warnings || []).length) chips.push(chip("提醒", (a.warnings || []).length + " 条"));
    document.getElementById("comparison-detail-metrics").innerHTML = chips.join("");
  }

  function cmpRenderFi(a) {
    const fi = a.feature_importance || null;
    const sub = document.getElementById("comparison-fi-sub");
    const el = document.getElementById("comparison-fi-chart");
    const featEl = document.getElementById("comparison-fi-features-chart");
    // helper: 渲染横向条形图
    function drawBars(container, items, subLabel, isDomain) {
      if (!container) return;
      const labels = items.map(function (f) { return f.label || f.domain || f.feature || ""; });
      const vals = items.map(function (f) { return Math.max(0, Number(f.importance) || 0) * 100; });
      const maxV = Math.max.apply(null, vals.concat([1]));
      container.style.height = Math.max(240, items.length * 28 + 54) + "px";
      cmpChart(container.id, {
        animation: false,
        grid: { left: 166, right: 64, top: 12, bottom: 30 },
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, formatter: function (ps) {
          const p = ps[0]; const f = items[p.dataIndex] || {};
          if (isDomain) {
            const names = (f.features || []).slice(0, 8).map(function (x) { return x.label || x.feature; }).join("、");
            let tip = escapeHtml(f.label || f.domain || "") + "：" + cmpNum(p.value, 1) + "%";
            if (names) tip += "<br>" + escapeHtml(names);
            else if (f.domain === "extra_lipid") tip += "<br>模型已纳入；本目标样本少，未检出稳定贡献";
            return tip;
          }
          const sd = f.std != null ? " · 折间标准差 ±" + cmpNum((Number(f.std) || 0) * 100, 1) + "%" : "";
          return escapeHtml(f.label || f.feature || "") + "：" + cmpNum(p.value, 1) + "%" + sd;
        } },
        xAxis: { type: "value", max: Math.min(100, Math.max(5, Math.ceil(maxV * 1.25 / 5) * 5)), axisLabel: { fontSize: 10, color: "#5B6961", formatter: function (v) { return v + "%"; } }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
        yAxis: { type: "category", inverse: true, data: labels, axisLabel: { fontSize: 11, color: "#2F3D35", width: 154, overflow: "truncate" }, axisTick: { show: false } },
        series: [{ type: "bar", data: vals, barMaxWidth: 16, itemStyle: { color: isDomain ? "#2E6B57" : "#14503F", borderRadius: [0, 4, 4, 0] }, label: { show: true, position: "right", fontSize: 10, color: "#5B6961", formatter: function (p) { return cmpNum(p.value, 1) + "%"; } } }]
      });
    }
    const featDetails = featEl ? featEl.closest("details") : null;
    const featSummary = featDetails ? featDetails.querySelector("summary") : null;
    if (!fi || ((!fi.domains || !fi.domains.length) && (!fi.features || !fi.features.length))) {
      if (sub) sub.textContent = "该算法未得到稳定的特征重要性";
      cmpShowNoChart("comparison-fi-chart", "该算法未得到稳定的特征重要性（弱模型或验证折无正贡献）。");
      if (featEl) cmpClearChart(featEl.id);
      if (featDetails) featDetails.hidden = true;
      if (featSummary) featSummary.textContent = "查看单个特征（0 项）";
      return;
    }
    const items = (fi.domains && fi.domains.length) ? fi.domains : fi.features;
    const isDomain = !!(fi.domains && fi.domains.length);
    if (sub) {
      if (fi.method === "permutation_train") {
        sub.textContent = (isDomain ? "按特征域归并 · " : "") + "训练集排列重要性（仅参考；验证折未检出稳定正贡献）";
      } else {
        sub.textContent = (isDomain ? "按特征域归并 · " : "") + "排列重要性 · 各折平均 · " + (fi.method_label || "");
      }
    }
    const mainItems = items;
    drawBars(el, mainItems, "domain", isDomain);
    if (isDomain) {
      registerChartData("comparison-fi-chart", cmpFilePrefix("特征域重要性", cmp.detail),
        ["特征域", "重要性(%)"],
        mainItems.map(function (f) { return [f.label || f.domain || "", Number(((Number(f.importance) || 0) * 100).toFixed(4))]; }));
    } else {
      registerChartData("comparison-fi-chart", cmpFilePrefix("特征重要性", cmp.detail),
        ["特征", "重要性(%)", "折间标准差(%)"],
        mainItems.map(function (f) {
          return [f.label || f.feature || "", Number(((Number(f.importance) || 0) * 100).toFixed(4)),
            f.std != null ? Number(((Number(f.std) || 0) * 100).toFixed(4)) : ""];
        }));
    }
    const featItems = (fi.features || []);
    if (featEl) {
      if (featItems.length) {
        if (featDetails) featDetails.hidden = false;
        if (featSummary) featSummary.textContent = "查看单个特征（" + featItems.length + " 项）";
        drawBars(featEl, featItems, "feature", false);
      } else {
        if (featDetails) featDetails.hidden = true;
        if (featSummary) featSummary.textContent = "查看单个特征（0 项）";
        cmpClearChart(featEl.id);
      }
    }
  }

  function cmpRenderPr(a, cd) {
    const card = document.getElementById("comparison-pr-card");
    if (!card) return;
    card.hidden = false;
    if (!cd) { cmpShowNoChart("comparison-pr-chart", "该算法没有导出可用分类概率"); return; }
    document.getElementById("comparison-pr-title").textContent = "PR 曲线 · " + cmpAlgoLabel(a);
    document.getElementById("comparison-pr-sub").textContent = "OOF PR · AP " + cmpNum(cmpMetric(a, "ap"), 3) + " · 虚线为阳性比例 " + cmpNum(cd.posRate, 3);
    registerChartData("comparison-pr-chart", cmpFilePrefix(cmpShortAlgo(a.algo) + "_PR曲线", cmp.detail),
      ["召回率 Recall", "精确率 Precision"],
      cd.pr.map(function (pt) { return [pt[0], pt[1]]; }));
    cmpChart("comparison-pr-chart", {
      animation: false,
      grid: { left: 54, right: 22, top: 16, bottom: 42 },
      tooltip: { trigger: "item", formatter: function (p) {
        if (p.seriesName === "阳性比例") return "";
        return escapeHtml(p.seriesName || "PR") + "<br>召回率 " + cmpNum(p.value[0], 3) + " · 精确率 " + cmpNum(p.value[1], 3);
      } },
      xAxis: { type: "value", min: 0, max: 1, name: "召回率 Recall", nameLocation: "middle", nameGap: 26, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961" }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
      yAxis: { type: "value", min: 0, max: 1.05, name: "精确率 Precision", nameLocation: "middle", nameGap: 38, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961" }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
      series: [
        { name: "阳性比例", type: "line", data: [[0, cd.posRate], [1, cd.posRate]], symbol: "none", silent: true, lineStyle: { color: "#BCC6BD", type: "dashed", width: 1 } },
        { name: "PR", type: "line", data: cd.pr, symbol: "none", lineStyle: { color: "#14503F", width: 2 }, areaStyle: { color: "rgba(20,80,63,0.08)" } }
      ]
    });
  }

  function cmpRenderResidual(a) {
    const card = document.getElementById("comparison-residual-card");
    if (!card) return;
    card.hidden = false;
    const oof = a.oof || {};
    const yTrue = (oof.true || []).map(Number), yPred = (oof.pred || []).map(Number);
    const res = [];
    for (let i = 0; i < Math.min(yTrue.length, yPred.length); i++) {
      if (Number.isFinite(yTrue[i]) && Number.isFinite(yPred[i])) res.push(yPred[i] - yTrue[i]);
    }
    document.getElementById("comparison-residual-sub").textContent = "残差 = OOF 预测 − 观察值 · 越集中在 0 附近越好";
    if (!res.length) { cmpShowNoChart("comparison-residual-chart", "该算法没有导出 OOF 残差"); return; }
    let lo = Math.min.apply(null, res), hi = Math.max.apply(null, res);
    if (lo === hi) { lo -= 1; hi += 1; }
    const nBins = Math.min(24, Math.max(8, Math.ceil(Math.sqrt(res.length))));
    const width = (hi - lo) / nBins;
    const counts = new Array(nBins).fill(0);
    res.forEach(function (v) {
      let b = Math.floor((v - lo) / width);
      if (b >= nBins) b = nBins - 1;
      if (b < 0) b = 0;
      counts[b]++;
    });
    const data = counts.map(function (c, i) { return [Number((lo + (i + 0.5) * width).toPrecision(6)), c]; });
    registerChartData("comparison-residual-chart", cmpFilePrefix(cmpShortAlgo(a.algo) + "_残差分布", cmp.detail),
      ["残差中心", "行数"], data.map(function (d) { return [d[0], d[1]]; }));
    const maxCount = Math.max.apply(null, counts);
    cmpChart("comparison-residual-chart", {
      animation: false,
      grid: { left: 48, right: 18, top: 16, bottom: 42 },
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, formatter: function (ps) {
        const p = ps[0];
        return "残差中心 " + cmpNum(p.value[0], 3) + " · " + p.value[1] + " 行";
      } },
      xAxis: { type: "value", min: lo, max: hi, name: "残差", nameLocation: "middle", nameGap: 26, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961", formatter: function (v) { return Number(v).toPrecision(3); } }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
      yAxis: { type: "value", min: 0, max: Math.max(1, Math.ceil(maxCount * 1.15)), name: "行数", nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961" }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
      series: [{ name: "残差", type: "bar", data: data, barWidth: "88%", itemStyle: { color: "#8FA99A" }, markLine: { silent: true, symbol: "none", lineStyle: { color: "#C25E3D", type: "dashed", width: 1.2 }, data: [{ xAxis: 0, label: { formatter: "0", fontSize: 9, color: "#8A5A14" } }] } }]
    });
  }

  function cmpRenderOof(d) {
    const a = cmpSelectedAlgo(d);
    if (!a) { cmpShowNoChart("comparison-oof-chart", "暂无算法"); return; }
    const oof = a.oof || {};
    if (!oof.true || !oof.true.length) { cmpShowNoChart("comparison-oof-chart", "该算法没有导出 OOF 明细"); return; }
    if (d.task === "regression") {
      document.getElementById("comparison-oof-title").textContent = "预测值 vs 观察值 · " + cmpAlgoLabel(a);
      document.getElementById("comparison-oof-sub").textContent = "OOF 预测散点；点越贴近对角线越好";
      const trueVals = oof.true.map(Number), predVals = (oof.pred || []).map(Number);
      const pairs = [];
      for (let i = 0; i < Math.min(trueVals.length, predVals.length); i++) {
        if (Number.isFinite(trueVals[i]) && Number.isFinite(predVals[i])) pairs.push([trueVals[i], predVals[i]]);
      }
      if (!pairs.length) { cmpShowNoChart("comparison-oof-chart", "无可用 OOF 数据"); return; }
      registerChartData("comparison-oof-chart", cmpFilePrefix(cmpShortAlgo(a.algo) + "_OOF散点", d),
        ["序号", "观察值", "OOF 预测"], pairs.map(function (p, i) { return [i + 1, p[0], p[1]]; }));
      const all = trueVals.concat(predVals).filter(Number.isFinite);
      let lo = Math.min.apply(null, all), hi = Math.max.apply(null, all);
      if (lo === hi) { lo -= 1; hi += 1; }
      const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
      cmpChart("comparison-oof-chart", {
        animation: false,
        grid: { left: 54, right: 20, top: 16, bottom: 42 },
        tooltip: { trigger: "item", formatter: function (p) {
          if (p.seriesName === "identity") return "";
          return "观察值：" + cmpNum(p.value[0], 3) + "<br>OOF 预测：" + cmpNum(p.value[1], 3);
        } },
        xAxis: { type: "value", min: lo, max: hi, name: "观察值", nameLocation: "middle", nameGap: 26, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961", formatter: function (v) { return Number(v).toPrecision(4); } }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
        yAxis: { type: "value", min: lo, max: hi, name: "OOF 预测", nameLocation: "middle", nameGap: 38, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961", formatter: function (v) { return Number(v).toPrecision(4); } }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
        series: [
          { name: "identity", type: "line", data: [[lo, lo], [hi, hi]], symbol: "none", silent: true, lineStyle: { color: "#BCC6BD", type: "dashed", width: 1 } },
          { name: "OOF", type: "scatter", data: pairs, symbolSize: 5, itemStyle: { color: "#14503F", opacity: 0.55 } }
        ]
      });
      document.getElementById("comparison-confusion-card").hidden = true;
      document.getElementById("comparison-pr-card").hidden = true;
      setChartExportReady("comparison-pr-chart", false);
      delete CHART_PAYLOADS["comparison-pr-chart"];
      cmpRenderResidual(a);
    } else {
      const cd = cmpCurveData(oof.true, oof.proba);
      document.getElementById("comparison-oof-title").textContent = "ROC 曲线 · " + cmpAlgoLabel(a);
      document.getElementById("comparison-oof-sub").textContent = cd ? "OOF ROC · AUC " + cmpNum(cmpMetric(a, "auc"), 3) + " · 0.5 为随机基准" : "该算法没有导出分类概率";
      if (!cd) {
        cmpShowNoChart("comparison-oof-chart", "该算法没有导出分类概率");
        cmpShowNoChart("comparison-pr-chart", "该算法没有导出可用分类概率");
        document.getElementById("comparison-pr-card").hidden = false;
        document.getElementById("comparison-confusion-card").hidden = true;
        document.getElementById("comparison-residual-card").hidden = true;
        setChartExportReady("comparison-confusion-chart", false);
        setChartExportReady("comparison-residual-chart", false);
        return;
      }
      registerChartData("comparison-oof-chart", cmpFilePrefix(cmpShortAlgo(a.algo) + "_ROC曲线", d),
        ["假阳性率 FPR", "真阳性率 TPR"], cd.roc.map(function (pt) { return [pt[0], pt[1]]; }));
      cmpChart("comparison-oof-chart", {
        animation: false,
        grid: { left: 54, right: 22, top: 16, bottom: 42 },
        tooltip: { trigger: "item", formatter: function (p) {
          if (p.seriesName === "随机线") return "";
          return "FPR " + cmpNum(p.value[0], 3) + " · TPR " + cmpNum(p.value[1], 3);
        } },
        xAxis: { type: "value", min: 0, max: 1, name: "假阳性率 FPR", nameLocation: "middle", nameGap: 26, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961" }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
        yAxis: { type: "value", min: 0, max: 1, name: "真阳性率 TPR", nameLocation: "middle", nameGap: 38, nameTextStyle: { fontSize: 11, color: "#5B6961" }, axisLabel: { fontSize: 10, color: "#5B6961" }, splitLine: { lineStyle: { color: "#E6EAE4" } } },
        series: [
          { name: "随机线", type: "line", data: [[0, 0], [1, 1]], symbol: "none", silent: true, lineStyle: { color: "#BCC6BD", type: "dashed", width: 1 } },
          { name: "ROC", type: "line", data: cd.roc, symbol: "none", lineStyle: { color: "#14503F", width: 2 }, areaStyle: { color: "rgba(20,80,63,0.08)" } }
        ]
      });
      cmpRenderPr(a, cd);
      document.getElementById("comparison-confusion-card").hidden = false;
      document.getElementById("comparison-residual-card").hidden = true;
      setChartExportReady("comparison-residual-chart", false);
      delete CHART_PAYLOADS["comparison-residual-chart"];
      const m = a.metrics || {};
      registerChartData("comparison-confusion-chart", cmpFilePrefix(cmpShortAlgo(a.algo) + "_混淆矩阵", d),
        ["实际", "预测", "行数"], [
          ["实际低值", "预测低值", Number(m.tn || 0)],
          ["实际低值", "预测高值", Number(m.fp || 0)],
          ["实际高值", "预测低值", Number(m.fn || 0)],
          ["实际高值", "预测高值", Number(m.tp || 0)]
        ]);
      const cells = [[0, 0, m.tn || 0], [1, 0, m.fp || 0], [0, 1, m.fn || 0], [1, 1, m.tp || 0]];
      const maxCount = Math.max(1, ...cells.map(function (c) { return Number(c[2]) || 0; }));
      cmpChart("comparison-confusion-chart", {
        animation: false,
        grid: { left: 66, right: 16, top: 18, bottom: 52 },
        tooltip: { formatter: function (p) {
          const row = p.value[1] === 0 ? "实际低值" : "实际高值";
          const col = p.value[0] === 0 ? "预测低值" : "预测高值";
          return row + " / " + col + "：" + p.value[2] + " 行";
        } },
        xAxis: { type: "category", data: ["预测低值", "预测高值"], axisLabel: { fontSize: 11, color: "#5B6961" }, splitArea: { show: true } },
        yAxis: { type: "category", data: ["实际低值", "实际高值"], axisLabel: { fontSize: 11, color: "#5B6961" }, splitArea: { show: true } },
        visualMap: { min: 0, max: maxCount, calculable: false, orient: "horizontal", left: "center", bottom: 4, itemWidth: 10, itemHeight: 60, textStyle: { fontSize: 10, color: "#5B6961" }, inRange: { color: ["#F2F4F0", "#B9CFC1", "#14503F"] } },
        series: [{ type: "heatmap", data: cells, label: { show: true, fontSize: 16, fontWeight: 600, color: "#1F2E26", formatter: function (p) { return String(p.value[2]); } }, itemStyle: { borderColor: "#FFFFFF", borderWidth: 2 } }]
      });
    }
  }

  function cmpRenderSelected(d) {
    const a = cmpSelectedAlgo(d);
    if (!a) return;
    cmp.selectedAlgo = a.algo;
    const titleEl = document.getElementById("comparison-detail-title");
    const subEl = document.getElementById("comparison-detail-sub");
    if (titleEl) titleEl.textContent = "当前算法详情 · " + cmpAlgoLabel(a);
    if (subEl) {
      const bits = ["#" + (a.rank || "—"), d.task_label || d.task || ""];
      if ((a.warnings || []).length) bits.push("⚠ " + (a.warnings || []).length + " 条提醒");
      subEl.textContent = bits.filter(Boolean).join(" · ") + " · 点击上方任意算法行切换";
    }
    const rows = document.querySelectorAll("#comparison-table .comparison-row");
    Array.prototype.slice.call(rows).forEach(function (row) {
      row.classList.toggle("is-selected", row.getAttribute("data-algo") === a.algo);
    });
    cmpRenderDetailMetrics(a, d);
    cmpRenderFi(a);
    cmpRenderOof(d);
    if (d.task === "classification") {
      document.getElementById("comparison-pr-card").hidden = false;
      document.getElementById("comparison-residual-card").hidden = true;
    } else {
      document.getElementById("comparison-pr-card").hidden = true;
      document.getElementById("comparison-residual-card").hidden = false;
    }
    cmpRenderCurves(d);
  }

  function cmpRenderTable(d) {
    const algos = d.algorithms || [];
    const isReg = d.task === "regression";
    document.getElementById("comparison-table-title").textContent = isReg ? "回归指标明细" : "分类指标明细";
    document.getElementById("comparison-table-sub").textContent = isReg ? "按 R² 排序 · 点击任意行查看该算法的完整指标、预测散点、残差与特征重要性" : "按 ROC-AUC 排序 · 点击任意行查看该算法的完整指标、ROC/PR、混淆矩阵与特征重要性";
    const head = isReg
      ? ["排名", "算法", "R²", "RMSE", "MSE", "MAE", "MedAE", "最大误差", "解释方差", "Pearson r", "Spearman ρ", "偏倚", "逐折 R²（均值 ± 标准差）", "警告"]
      : ["排名", "算法", "AUC", "AP", "F1", "平衡准确率", "准确率", "精确率", "召回率", "特异度", "MCC", "Cohen's κ", "Brier", "Log loss", "逐折 AUC（均值 ± 标准差）", "警告"];
    let html = "<thead><tr>" + head.map(function (h) { return "<th>" + escapeHtml(h) + "</th>"; }).join("") + "</tr></thead><tbody>";
    algos.forEach(function (a) {
      const m = a.metrics || {};
      const foldText = cmpNum(m.fold_primary_mean, 3) + " ± " + cmpNum(m.fold_primary_std, 3);
      const warn = (a.warnings || []).length ? "⚠ " + (a.warnings || []).length : "—";
      const cells = isReg
        ? [a.rank || "—", cmpAlgoLabel(a), cmpNum(m.r2, 4), cmpNum(m.rmse, 3), cmpNum(m.mse, 3), cmpNum(m.mae, 3), cmpNum(m.median_ae, 3), cmpNum(m.max_error, 3), cmpNum(m.explained_variance, 3), cmpNum(m.pearson_r, 3), cmpNum(m.spearman_rho, 3), cmpNum(m.bias, 3), foldText, warn]
        : [a.rank || "—", cmpAlgoLabel(a), cmpNum(m.auc, 4), cmpNum(m.ap, 4), cmpNum(m.f1, 3), cmpNum(m.balanced_acc, 3), cmpNum(m.acc, 3), cmpNum(m.precision, 3), cmpNum(m.recall, 3), cmpNum(m.specificity, 3), cmpNum(m.mcc, 3), cmpNum(m.cohen_kappa, 3), cmpNum(m.brier, 3), cmpNum(m.log_loss, 3), foldText, warn];
      html += '<tr class="comparison-row" data-algo="' + escapeHtml(a.algo) + '" tabindex="0">' + cells.map(function (c, idx) {
        return idx === 1 ? "<td><strong>" + escapeHtml(c) + "</strong></td>" : "<td>" + escapeHtml(c) + "</td>";
      }).join("") + "</tr>";
    });
    html += "</tbody>";
    const table = document.getElementById("comparison-table");
    table.innerHTML = html;
    Array.prototype.slice.call(table.querySelectorAll(".comparison-row")).forEach(function (row) {
      function pick() {
        const name = row.getAttribute("data-algo");
        const sel = document.getElementById("comparison-algo-select");
        if (sel) sel.value = name;
        cmp.selectedAlgo = name;
        cmpRenderSelected(d);
      }
      row.addEventListener("click", pick);
      row.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); pick(); }
      });
    });
    const failed = d.failed_algorithms || [];
    const failedEl = document.getElementById("comparison-failed");
    if (failed.length) {
      failedEl.hidden = false;
      failedEl.innerHTML = "<strong>未参与排名的算法：</strong>" + failed.map(function (f) {
        return "<span>" + escapeHtml(f.label || f.algo) + "：" + escapeHtml(f.reason || "训练未成功") + "</span>";
      }).join("");
    } else {
      failedEl.hidden = true;
      failedEl.innerHTML = "";
    }
  }

  function cmpRenderDetail(d) {
    cmp.detail = d;
    document.getElementById("comparison-content").hidden = false;
    document.getElementById("comparison-empty").hidden = true;
    const cv = d.cv || {};
    const isFormula = !!(cv.aggregation || cv.n_readouts);
    const tr = function (x) {
      return (window.LNPI18N && window.LNPI18N.translateString) ? window.LNPI18N.translateString(x) : x;
    };
    const metaBits = [
      tr(d.task_label || d.task),
      tr(cv.kind === "group" ? "分组交叉验证" : "交叉验证"),
      (cv.n_splits || "—") + tr(" 折"),
      (cv.n_rows || "—") + tr(isFormula ? " 个配方" : " 行"),
      (cv.n_groups || "—") + tr(" 篇文献"),
      (isFormula && cv.n_readouts ? tr("原始读数 ") + cv.n_readouts + tr(" 条") : null),
      (isFormula && cv.aggregation ? tr("聚合：") + tr(cv.aggregation) : null),
      (d.algorithms || []).length + tr(" 个算法")
    ].filter(Boolean);
    document.getElementById("comparison-meta").textContent = metaBits.join(" · ");

    const algos = d.algorithms || [];
    cmp.selectedAlgo = algos.length ? algos[0].algo : null;
    const sel = document.getElementById("comparison-algo-select");
    sel.innerHTML = algos.map(function (a) {
      return '<option value="' + escapeHtml(a.algo) + '">' + escapeHtml("#" + (a.rank || "-") + " " + cmpAlgoLabel(a)) + "</option>";
    }).join("");
    if (cmp.selectedAlgo) sel.value = cmp.selectedAlgo;

    cmp.chartIds.forEach(function (id) {
      setChartExportReady(id, false);
      delete CHART_PAYLOADS[id];
    });
    cmpRenderKpis(d);
    cmpRenderPrimary(d);
    cmpRenderFold(d);
    cmpRenderSecondary(d);
    cmpRenderThird(d);
    cmpRenderBubble(d);
    cmpRenderTable(d);

    const content = document.getElementById("comparison-content");
    content.classList.remove("is-ready");
    window.requestAnimationFrame(function () {
      cmpRenderSelected(d);
      content.classList.add("is-ready");
      cmp.chartIds.forEach(function (id) {
        const el = document.getElementById(id);
        if (el && window.echarts) {
          const inst = window.echarts.getInstanceByDom(el);
          if (inst) { try { inst.resize(); } catch (e) { /* ignore */ } }
        }
      });
    });
  }

  async function cmpLoadDetail() {
    if (!cmp.targetKey || !cmp.task) return;
    cmp.loading = true;
    document.getElementById("comparison-meta").textContent = "正在加载算法对比结果…";
    try {
      const res = await apiRequest("/api/v1/evidence/algorithm-comparisons/" + encodeURIComponent(cmp.targetKey) + "/" + cmp.task);
      cmpRenderDetail(res.data || {});
    } catch (err) {
      document.getElementById("comparison-content").hidden = true;
      document.getElementById("comparison-empty").hidden = false;
      document.getElementById("comparison-empty").innerHTML = '<p class="muted">' + escapeHtml(err.message || "算法对比结果加载失败") + '</p>';
      document.getElementById("comparison-meta").textContent = "";
    } finally {
      cmp.loading = false;
    }
  }

  function cmpRenderControls() {
    const index = cmp.index || {};
    const targets = index.targets || [];
    const targetEl = document.getElementById("comparison-targets");
    const taskEl = document.getElementById("comparison-tasks");
    targetEl.innerHTML = "";
    taskEl.innerHTML = "";
    const ordered = targets.slice().sort(function (a, b) {
      const ia = TARGET_ORDER.indexOf(a.target_key), ib = TARGET_ORDER.indexOf(b.target_key);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
    ordered.forEach(function (t) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "comparison-pill" + (t.target_key === cmp.targetKey ? " is-active" : "");
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", t.target_key === cmp.targetKey ? "true" : "false");
      btn.textContent = TARGET_SHORT[t.target_key] || t.label || t.target_key;
      btn.addEventListener("click", function () {
        if (cmp.targetKey === t.target_key) return;
        cmp.targetKey = t.target_key;
        const avail = (t.tasks || {});
        if (!avail[cmp.task]) cmp.task = avail.regression ? "regression" : (avail.classification ? "classification" : null);
        cmpRenderControls();
        if (cmp.task) cmpLoadDetail(); else cmpShowEmpty();
      });
      targetEl.appendChild(btn);
    });
    const cur = ordered.find(function (t) { return t.target_key === cmp.targetKey; });
    const tasks = cur ? (cur.tasks || {}) : {};
    [["regression", "回归"], ["classification", "分类"]].forEach(function (pair) {
      const key = pair[0];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "comparison-pill" + (key === cmp.task ? " is-active" : "");
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", key === cmp.task ? "true" : "false");
      if (!tasks[key]) {
        btn.disabled = true;
        btn.title = "尚未导出该任务";
      }
      btn.textContent = pair[1] + (tasks[key] ? "" : "（暂无）");
      btn.addEventListener("click", function () {
        if (!tasks[key] || cmp.task === key) return;
        cmp.task = key;
        cmpRenderControls();
        cmpLoadDetail();
      });
      taskEl.appendChild(btn);
    });
  }

  function cmpShowEmpty() {
    document.getElementById("comparison-content").hidden = true;
    document.getElementById("comparison-empty").hidden = false;
    document.getElementById("comparison-meta").textContent = "";
  }

  async function initComparison() {
    if (cmp.started) return;
    cmp.started = true;
    try {
      const res = await apiRequest("/api/v1/evidence/algorithm-comparisons");
      const data = res.data || {};
      cmp.index = data;
      const targets = data.targets || [];
      if (!targets.length) {
        document.getElementById("comparison-targets").innerHTML = "";
        document.getElementById("comparison-tasks").innerHTML = "";
        cmpShowEmpty();
        return;
      }
      const preferred = targets.find(function (t) { return t.target_key === "phys:ee_pct"; }) || targets[0];
      cmp.targetKey = preferred.target_key;
      const tasks = preferred.tasks || {};
      cmp.task = tasks.regression ? "regression" : (tasks.classification ? "classification" : null);
      cmpRenderControls();
      if (cmp.task) cmpLoadDetail(); else cmpShowEmpty();
    } catch (err) {
      cmpShowEmpty();
      document.getElementById("comparison-empty").innerHTML = '<p class="muted">' + escapeHtml(err.message || "算法对比结果加载失败") + '</p>';
    }
  }

  const cmpSelect = document.getElementById("comparison-algo-select");
  if (cmpSelect) cmpSelect.addEventListener("change", function () {
    if (!cmp.detail) return;
    cmp.selectedAlgo = cmpSelect.value;
    cmpRenderSelected(cmp.detail);
  });
  const cmpTableOofBtn = document.getElementById("comparison-table-oof-btn");
  if (cmpTableOofBtn) cmpTableOofBtn.addEventListener("click", function () {
    const detailEl = document.getElementById("comparison-detail-card");
    if (detailEl && detailEl.scrollIntoView) detailEl.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  Array.prototype.slice.call(document.querySelectorAll("#comparison-curve-tabs [data-curve-mode]")).forEach(function (btn) {
    btn.addEventListener("click", function () {
      cmp.curveMode = btn.getAttribute("data-curve-mode") === "pr" ? "pr" : "roc";
      Array.prototype.slice.call(document.querySelectorAll("#comparison-curve-tabs [data-curve-mode]")).forEach(function (b) {
        const on = b === btn;
        b.classList.toggle("is-active", on);
        b.setAttribute("aria-selected", on ? "true" : "false");
      });
      if (cmp.detail) cmpRenderCurves(cmp.detail);
    });
  });
  Array.prototype.slice.call(document.querySelectorAll(".comparison-fi-details")).forEach(function (det) {
    det.addEventListener("toggle", function () {
      if (!det.open) return;
      const el = document.getElementById("comparison-fi-features-chart");
      if (el && window.echarts) {
        const inst = window.echarts.getInstanceByDom(el);
        if (inst) window.requestAnimationFrame(function () { try { inst.resize(); } catch (e) { /* ignore */ } });
      }
    });
  });
  Array.prototype.slice.call(document.querySelectorAll("[data-export-png]")).forEach(function (btn) {
    btn.addEventListener("click", function () {
      exportChartPng(btn.getAttribute("data-export-png"));
    });
  });
  Array.prototype.slice.call(document.querySelectorAll("[data-export-csv]")).forEach(function (btn) {
    btn.addEventListener("click", function () {
      exportChartCsv(btn.getAttribute("data-export-csv"));
    });
  });
  tabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
      activate(tab.getAttribute("data-evidence-tab"), { updateHash: true });
    });
  });

  Array.prototype.slice.call(document.querySelectorAll("[data-evidence-goto]")).forEach(function (btn) {
    btn.addEventListener("click", function () {
      activate(btn.getAttribute("data-evidence-goto"), { updateHash: true });
      const main = document.querySelector(".evidence-page, main") || document.body;
      if (main && main.scrollIntoView) document.querySelector(".tabs").scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });

  function fromHash() {
    const hash = (window.location.hash || "").replace(/^#/, "");
    if (!hash) { activate("overview", { updateHash: false }); return; }
    if (["overview", "data", "models", "algorithms", "literature"].indexOf(hash) >= 0) {
      activate(hash, { updateHash: false });
      return;
    }
    if (hash === "boundaries") {
      activate("overview", { updateHash: false });
      const el = document.getElementById("boundaries");
      if (el) window.requestAnimationFrame(function () { el.scrollIntoView({ block: "start" }); });
      return;
    }
    const el = document.getElementById(hash);
    if (el) {
      const panel = el.closest("[data-evidence-panel]");
      activate(panel ? panel.getAttribute("data-evidence-panel") : "overview", { updateHash: false });
      window.requestAnimationFrame(function () { el.scrollIntoView({ block: "start" }); });
    } else {
      activate("overview", { updateHash: false });
    }
  }

  window.addEventListener("hashchange", fromHash);
  fromHash();

  let resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      instances.forEach(function (c) { try { c.resize(); } catch (e) { /* ignore */ } });
    }, 120);
  });
})();