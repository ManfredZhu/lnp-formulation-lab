/* Candidate Screening — parameter form, ranked table, Pareto chart, chart PNG export */
(function () {
  "use strict";
  const { $, $all, escapeHtml, apiRequest, fmtNumber, fmtCompact, statusClass } = window.LNP;
  const form = $("#screening-form");
  if (!form) return;

  const resultsPanel = $("#screening-results");
  const statusEl = $("#screening-status");
  const summaryEl = $("#screening-summary");
  const notesEl = $("#screening-notes");
  const tbody = $("#screening-tbody");
  const caveatEl = $("#screening-caveat");
  const chartEl = $("#pareto-chart");
  const chartTitleEl = $("#screening-chart-title");
  const chartHintEl = $("#screening-chart-hint");
  const btnRun = $("#btn-run-screening");
  const btnChart = $("#btn-export-chart");

  let currentResult = null;
  let chartInstance = null;
  let chartItems = [];
  let selectedRank = null;

  const TARGET_ORDER = ["phys:size_nm", "phys:pdi", "phys:ee_pct", "phys:zeta_potential_mv"];
  const TARGET_SHORT = { "phys:size_nm": "粒径 nm", "phys:pdi": "PDI", "phys:ee_pct": "EE %", "phys:zeta_potential_mv": "Zeta mV" };
  const TARGET_DIGITS = { "phys:size_nm": 1, "phys:pdi": 3, "phys:ee_pct": 1, "phys:zeta_potential_mv": 2 };
  const SLOT_FIELDS = [
    ["ionizable_lipid", "ionizable_lipid_mol_pct", "ionizable"],
    ["helper_lipid", "helper_lipid_mol_pct", "helper"],
    ["sterol", "sterol_mol_pct", "sterol"],
    ["peg_lipid", "peg_lipid_mol_pct", "peg"],
    ["extra_lipid", "extra_lipid_mol_pct", "extra"]
  ];
  const DEFAULT_PROCESS = {
    np_ratio: 6,
    buffer_ph: 4,
    flow_rate_ratio: 3,
    total_flow_rate: 12,
    mixing_method: "microfluidic (NanoAssemblr Ignite)"
  };

  
  function setStatus(msg, cls) {
    statusEl.textContent = msg || "";
    statusEl.className = "form-status" + (cls ? " " + cls : "");
  }

  const estimateEl = $("#candidate-estimate");
  const formulaEl = $("#candidate-formula");
  const stepHint = $("#s-step1-hint");
  const step2Hint = $("#s-step2-hint");
  const step3Hint = $("#s-step3-hint");
  const rankTh = $("#screening-rank-col");
  const guideRoot = document.querySelector(".screening-guide");
  const guideBadge = guideRoot ? guideRoot.querySelector(".card-head .badge") : null;
  let hasResult = false;

  function setScreeningStep(n, state, text) {
    const root = guideRoot || document;
    const li = root.querySelector('[data-s-step="' + n + '"]');
    if (!li) return;
    li.classList.toggle("is-active", state === "active");
    li.classList.toggle("is-done", state === "done");
    const badge = li.querySelector("[data-s-state]");
    if (badge) badge.textContent = text;
  }

  function selectedRadio(name) {
    const el = form.querySelector('input[name="' + name + '"]:checked');
    return el ? el.value : "";
  }

  function updateEstimate() {
    const ion = $all('input[name="ionizable_lipids"]:checked', form).length;
    const helper = $all('input[name="helper_lipids"]:checked', form).length;
    const sterol = selectedRadio("screening-sterol");
    const peg = selectedRadio("screening-peg");
    const extra = selectedRadio("screening-extra");
    const rankInput = form.querySelector('input[name="screening-rank-by"]:checked');
    const rankShort = rankInput ? (rankInput.dataset.short || "") : "";
    const rankIsEfficacy = !!(rankInput && rankInput.dataset.kind === "efficacy");
    const topN = selectedRadio("screening-top-n") || "12";
    const total = ion * helper;
    if (estimateEl) estimateEl.textContent = total > 5000 ? ">5000" : String(total);
    if (formulaEl) formulaEl.textContent = (ion && helper) ? ion + " 种可电离 × " + helper + " 种辅助 = " + total + " 个候选" + (extra ? " · 含额外组分" : "") : "选择脂质后自动计算";
    const ready = ion > 0 && helper > 0 && !!sterol && !!peg && total <= 5000;
    if (stepHint) stepHint.textContent = (ion === 0 && helper === 0) ? "至少各选 1 个可电离与辅助脂质" : (!ready ? (total > 5000 ? "组合超过 5000 上限，请减少选项" : "请同时选择可电离脂质、辅助脂质、甾醇与 PEG 脂质") : "组合已就绪，可在下方直接生成");
    if (step2Hint) step2Hint.textContent = rankShort ? ("当前：" + rankShort + (rankIsEfficacy ? "（研究性）" : "") + " · 展示 " + topN + " 条") : "选择排序目标与展示数量";
    if (step3Hint) step3Hint.textContent = "批量评估后最多展示 " + topN + " 个候选";
    if (total > 5000) {
      setScreeningStep(1, "active", "需调整");
    } else if (ready) {
      setScreeningStep(1, "done", "已完成");
    } else {
      setScreeningStep(1, "active", "进行中");
    }
    setScreeningStep(2, "done", "已选择");
    if (hasResult) setScreeningStep(3, "done", "已完成");
    else if (ready) setScreeningStep(3, "active", "可运行");
    else setScreeningStep(3, "todo", "待开始");
    if (guideBadge) guideBadge.textContent = hasResult ? "已完成" : (ready ? "可评估" : "第 1 步");
  }

  function collectPayload() {
    const errors = [];
    const ion = $all('input[name="ionizable_lipids"]:checked').map((x) => x.value);
    const helper = $all('input[name="helper_lipids"]:checked').map((x) => x.value);
    const sterol = selectedRadio("screening-sterol");
    const peg = selectedRadio("screening-peg");
    const extra = selectedRadio("screening-extra");
    const rankBy = selectedRadio("screening-rank-by");
    const topN = Number(selectedRadio("screening-top-n"));
    if (!ion.length) errors.push("至少选择一个可电离脂质");
    if (!helper.length) errors.push("至少选择一个辅助脂质");
    if (!sterol) errors.push("请选择甾醇");
    if (!peg) errors.push("请选择 PEG 脂质");
    if (!Number.isFinite(topN)) errors.push("展示数量必须为整数");
    if (errors.length) return { errors };
    const payload = {
      ionizable_lipids: ion,
      helper_lipids: helper,
      sterol: sterol,
      peg_lipids: [peg],
      rank_by: rankBy,
      top_n: Math.trunc(topN),
      objective_targets: ["phys:size_nm", "phys:pdi", "phys:ee_pct"],
      drop_out_of_domain: true,
      process: Object.assign({}, DEFAULT_PROCESS)
    };
    if (extra) payload.extra_lipid = extra;
    return { payload };
  }

  function renderComposition(input) {
    return SLOT_FIELDS.map(([nameField, pctField, cls]) => {
      if (!input[nameField]) return "";
      const pct = input[pctField] == null ? "—" : fmtCompact(input[pctField]);
      return '<span class="lipid-pill lipid-' + cls + '"><i></i>' + escapeHtml(input[nameField]) + ' ' + escapeHtml(pct) + '%</span>';
    }).join("");
  }

  function exploreUrlFor(input) {
    const params = new URLSearchParams();
    const pairs = [
      ["ionizable", "ionizable_lipid"], ["helper", "helper_lipid"],
      ["sterol", "sterol"], ["peg", "peg_lipid"], ["extra", "extra_lipid"],
    ];
    pairs.forEach(([key, field]) => {
      const raw = input[field];
      if (raw == null) return;
      const val = String(raw).trim();
      if (!val || ["N.A.", "NA", "None", "nan"].includes(val)) return;
      params.set(key, val);
    });
    let url = "/explore" + (params.toString() ? "?" + params.toString() : "");
    if (window.LNPI18N && window.LNPI18N.withLang) url = window.LNPI18N.withLang(url);
    return url;
  }

  function setLoading(loading) {
    btnRun.disabled = loading;
    if (loading) {
      btnRun.dataset.original = btnRun.textContent;
      btnRun.innerHTML = '<span class="loading" aria-hidden="true"></span> 筛选中…';
    } else if (btnRun.dataset.original) {
      btnRun.textContent = btnRun.dataset.original;
    }
  }

  function domainLabel(status) {
    switch (status) {
      case "in_domain": return "域内";
      case "borderline": return "边界";
      case "out_of_domain": return "域外";
      default: return status || "未知";
    }
  }

  function renderSummary(meta) {
    const items = [
      ["生成候选", meta.n_generated],
      ["已评分", meta.n_scored],
      ["域外剔除", meta.n_out_of_domain],
      ["保留", meta.n_kept],
      ["展示", meta.n_displayed],
      ["Pareto", meta.n_pareto],
      ["分组", meta.n_clusters],
      ["耗时", meta.elapsed_seconds + " s"]
    ];
    summaryEl.innerHTML = items.map(([k, v]) => '<span class="summary-pill">' + escapeHtml(k) + ' <strong>' + escapeHtml(v == null ? "—" : v) + '</strong></span>').join("");
  }

  function efficacyNumber(value, targetKey) {
    const num = Number(value);
    if (!Number.isFinite(num)) return null;
    if (targetKey === "family:silencing") return Math.max(0, (1 - Math.pow(10, -num)) * 100);
    return Math.pow(10, num);
  }

  function efficacyText(value, targetKey) {
    const num = Number(value);
    if (!Number.isFinite(num)) return "—";
    if (targetKey === "family:silencing") {
      if (num < 0) return "—";
      const knock = (1 - Math.pow(10, -num)) * 100;
      return (knock >= 99.5 ? ">99" : fmtNumber(knock, 0)) + "%";
    }
    const fold = Math.pow(10, num);
    return (fold >= 10 ? fmtNumber(fold, 0) : fmtNumber(fold, 2)) + "×";
  }

  function renderTable(candidates, meta) {
    const rankIsEfficacy = meta && meta.rank_kind === "exploratory_efficacy";
    const rankKey = meta && meta.rank_by;
    if (rankTh) {
      rankTh.hidden = !rankIsEfficacy;
      rankTh.textContent = rankIsEfficacy ? ("预测" + (meta.rank_by_short || meta.rank_by_label || "效力") + "（研究性）") : "";
    }
    tbody.innerHTML = candidates.map((c) => {
      const preds = c.predictions || {};
      const predCells = TARGET_ORDER.map((tk) => '<td class="num">' + escapeHtml(fmtNumber(preds[tk], TARGET_DIGITS[tk])) + '</td>').join("");
      const effVal = c.exploratory_efficacy ? c.exploratory_efficacy[rankKey] : null;
      const effCell = rankIsEfficacy
        ? '<td class="num"><strong class="eff-fold">' + escapeHtml(efficacyText(effVal, rankKey)) + '</strong><div class="cell-meta">研究性</div></td>'
        : "";
      const flags = [];
      if (c.is_pareto) flags.push('<span class="badge badge-ok">Pareto</span>');
      if (c.in_top_n) flags.push('<span class="badge badge-soft">前列候选</span>');
      if (c.is_cluster_representative) flags.push('<span class="badge badge-warn">组代表</span>');
      const clusterInfo = c.cluster_id ? '<div class="cell-meta">同组 ' + escapeHtml(c.cluster_size) + ' 个候选</div>' : "";
      return '<tr data-rank="' + escapeHtml(c.rank) + '">' +
        '<td class="mono">' + escapeHtml(c.rank) + '</td>' +
        '<td><div class="lipid-stack">' + renderComposition(c.input || {}) + '</div>' + clusterInfo + '</td>' +
        effCell + predCells +
        '<td><span class="evidence-chip ' + statusClass(c.domain_status) + '">' + escapeHtml(domainLabel(c.domain_status)) + '</span></td>' +
        '<td><div class="lipid-stack">' + flags.join(" ") + '</div></td>' +
        '<td><div class="screening-result-actions">' +
          '<button class="link-btn" type="button" data-explore-candidate="' + escapeHtml(c.candidate_number) + '">移至配方库</button>' +
        '</div></td>' +
        '</tr>';
    }).join("");
  }

  function downloadDataUrl(dataUrl, filename) {
    const parts = dataUrl.split(",");
    const bin = atob(parts[1] || "");
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const blob = new Blob([bytes], { type: "image/png" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function chartBarData() {
    const hasSelection = selectedRank !== null;
    return chartItems.map((item) => {
      const isSelected = String(item.rank) === String(selectedRank);
      return {
        value: item.value,
        rank: item.rank,
        candidate: item.candidate,
        itemStyle: {
          color: isSelected ? "#0D392C" : "#14503F",
          opacity: hasSelection && !isSelected ? 0.42 : 0.86
        }
      };
    });
  }

  function formatChartValue(value, rankKey, isEfficacy, withUnit) {
    if (isEfficacy) {
      if (rankKey === "family:silencing") return fmtNumber(value, 0) + (withUnit ? "%" : "");
      return (value >= 10 ? fmtNumber(value, 0) : fmtNumber(value, 2)) + (withUnit ? "×" : "");
    }
    const digits = TARGET_DIGITS[rankKey] == null ? 2 : TARGET_DIGITS[rankKey];
    return fmtNumber(value, digits) + (withUnit ? (TARGET_UNIT[rankKey] || "") : "");
  }

  const TARGET_UNIT = {
    "phys:size_nm": " nm",
    "phys:pdi": "",
    "phys:ee_pct": " %",
    "phys:zeta_potential_mv": " mV"
  };

  function selectCandidate(rank, opts) {
    const options = opts || {};
    selectedRank = String(rank);
    $all("#screening-tbody tr[data-rank]").forEach((tr) => {
      tr.classList.toggle("is-chart-selected", tr.getAttribute("data-rank") === selectedRank);
    });
    if (chartInstance && chartItems.length) {
      chartInstance.setOption({ series: [{ data: chartBarData() }] });
    }
    if (options.scroll) {
      const row = document.querySelector('#screening-tbody tr[data-rank="' + selectedRank + '"]');
      if (row) row.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  function renderChart(candidates, meta) {
    if (!chartEl || !window.echarts) return;
    const rankIsEfficacy = meta && meta.rank_kind === "exploratory_efficacy";
    const rankKey = meta && meta.rank_by;
    if (btnChart) btnChart.disabled = true;
    if (chartInstance) { try { chartInstance.dispose(); } catch (e) { /* ignore */ } chartInstance = null; }
    chartItems = [];
    candidates.forEach((c) => {
      let value = null;
      if (rankIsEfficacy) {
        value = efficacyNumber(c.exploratory_efficacy ? c.exploratory_efficacy[rankKey] : null, rankKey);
      } else {
        const raw = Number((c.predictions || {})[rankKey]);
        value = Number.isFinite(raw) ? raw : null;
      }
      if (!Number.isFinite(value)) return;
      chartItems.push({ value: value, rank: c.rank, candidate: c });
    });
    if (!chartItems.length) {
      chartEl.innerHTML = '<p class="muted" style="padding:16px">无可用候选用于绘图。</p>';
      return;
    }
    const shortLabel = meta.rank_by_short || meta.rank_by_label || "当前指标";
    const unit = rankIsEfficacy ? (rankKey === "family:silencing" ? "敲低百分比" : "倍数") : (TARGET_UNIT[rankKey] || "").trim();
    const chartTitle = rankIsEfficacy
      ? shortLabel + " · 研究性估计" + (unit ? "（" + unit + "）" : "")
      : "预测" + shortLabel + (unit ? "（" + unit + "）" : "");
    if (chartTitleEl) chartTitleEl.textContent = chartTitle;
    if (chartHintEl) chartHintEl.textContent = "按当前排序展示每个候选的预测值；点击柱形可定位下方候选组成。";
    chartEl.setAttribute("aria-label", chartTitle + " 柱状图");

    chartEl.innerHTML = "";
    if (chartEl.clientWidth > 0) chartInstance = echarts.init(chartEl, null, { renderer: "canvas" });
    if (!chartInstance) return;
    const showLabels = chartEl.clientWidth >= 720 && chartItems.length <= 12;
    const isSilencing = rankKey === "family:silencing";
    chartInstance.setOption({
      animation: false,
      grid: { left: 62, right: 24, top: 34, bottom: 46 },
      tooltip: {
        trigger: "item",
        formatter: function (p) {
          const c = p.data && p.data.candidate;
          if (!c) return "";
          const preds = c.predictions || {};
          const inp = c.input || {};
          const extraPart = inp.extra_lipid
            ? " / " + escapeHtml(inp.extra_lipid) + " " + escapeHtml(fmtCompact(inp.extra_lipid_mol_pct)) + "%"
            : "";
          const effLine = rankIsEfficacy && c.exploratory_efficacy
            ? shortLabel + "（研究性） " + efficacyText(c.exploratory_efficacy[rankKey], rankKey) + "<br>"
            : "";
          return "<strong>候选 #" + c.rank + "</strong><br>" +
            escapeHtml(inp.ionizable_lipid) + " " + escapeHtml(fmtCompact(inp.ionizable_lipid_mol_pct)) + "% / " +
            escapeHtml(inp.helper_lipid) + " " + escapeHtml(fmtCompact(inp.helper_lipid_mol_pct)) + "% / " +
            escapeHtml(inp.sterol) + " " + escapeHtml(fmtCompact(inp.sterol_mol_pct)) + "% / " +
            escapeHtml(inp.peg_lipid) + " " + escapeHtml(fmtCompact(inp.peg_lipid_mol_pct)) + "%" + extraPart + "<br>" + effLine +
            "粒径 " + fmtNumber(preds["phys:size_nm"], 1) + " nm · PDI " + fmtNumber(preds["phys:pdi"], 3) + "<br>" +
            "EE " + fmtNumber(preds["phys:ee_pct"], 1) + "% · Zeta " + fmtNumber(preds["phys:zeta_potential_mv"], 2) + " mV<br>" +
            "适用域：" + escapeHtml(domainLabel(c.domain_status));
        }
      },
      xAxis: {
        type: "category",
        data: chartItems.map((it) => "#" + it.rank),
        axisTick: { alignWithLabel: true },
        axisLabel: { fontSize: 12, color: "#5B6961", interval: "auto" },
        axisLine: { lineStyle: { color: "#BCC6BD" } }
      },
      yAxis: {
        type: "value",
        name: unit || "",
        nameTextStyle: { fontSize: 12, color: "#5B6961" },
        axisLabel: {
          fontSize: 12, color: "#5B6961",
          formatter: function (v) {
            if (rankIsEfficacy) {
              if (isSilencing) return fmtNumber(v, 0) + "%";
              const digits = v >= 10 ? 0 : (v >= 2 ? 1 : 2);
              return fmtNumber(v, digits) + "×";
            }
            return fmtNumber(v, 1);
          }
        },
        splitLine: { lineStyle: { color: "#E6EAE4" } }
      },
      series: [{
        name: shortLabel,
        type: "bar",
        barMaxWidth: 34,
        data: chartBarData(),
        emphasis: { itemStyle: { color: "#236A66" } },
        label: {
          show: showLabels,
          position: "top",
          fontSize: 11,
          color: "#38473F",
          formatter: function (p) {
            return formatChartValue(p.value, rankKey, rankIsEfficacy, false);
          }
        }
      }]
    });
    chartInstance.on("click", function (params) {
      const c = params.data && params.data.candidate;
      if (c) selectCandidate(c.rank, { scroll: true });
    });
    if (btnChart) btnChart.disabled = false;
    window.requestAnimationFrame(function () {
      if (chartInstance) { try { chartInstance.resize(); } catch (e) { /* ignore */ } }
    });
  }

  function renderResult(result) {
    currentResult = result;
    const meta = result.meta || {};
    let caveat = meta.caveat || "Experiment-prioritized candidates（优先验证候选），不是“最佳 LNP 配方”。";
    if (meta.rank_kind === "exploratory_efficacy") {
      caveat += " 当前按" + (meta.rank_by_short || "效力") + "研究性估计排序，仅供参考。";
    }
    caveatEl.textContent = caveat;
    renderSummary(meta);
    const notes = [];
    (meta.notes || []).forEach((n) => { if (n && !notes.includes(n)) notes.push(n); });
    notesEl.innerHTML = notes.map((n) => '<li>' + escapeHtml(n) + '</li>').join("");
    const notesFold = $("#screening-notes-fold");
    const notesCount = $("#screening-notes-count");
    if (notesFold) notesFold.hidden = notes.length === 0;
    if (notesCount) notesCount.textContent = "（" + notes.length + " 条）";
    // 先显示结果面板再初始化 ECharts，避免在 hidden 容器上初始化导致 canvas 宽度回退为 100px
    resultsPanel.hidden = false;
    selectedRank = null;
    renderChart(result.candidates || [], meta);
    renderTable(result.candidates || [], meta);
    hasResult = true;
    updateEstimate();
  }

  form.addEventListener("submit", async function (ev) {
    ev.preventDefault();
    const collected = collectPayload();
    if (collected.errors) {
      setStatus(collected.errors.join("；"), "is-error");
      return;
    }
    setStatus("正在生成候选并运行探索性参考模型批量推理…", "");
    setLoading(true);
    try {
      const res = await apiRequest("/api/v1/screening", { method: "POST", body: { input: collected.payload } });
      renderResult(res.data);
      setStatus("筛选完成。请阅读结果中的边界提示。", "is-ok");
      resultScroll();
    } catch (err) {
      let msg = err.message || "筛选失败";
      if (err.details && Array.isArray(err.details.errors)) {
        msg = err.details.errors.map((e) => (e.field ? e.field + "：" : "") + (e.message || "")).join("；");
      }
      
      setStatus("筛选失败：" + msg, "is-error");
    } finally {
      setLoading(false);
    }
  });

  function resultScroll() {
    if (resultsPanel) {
      resultsPanel.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  form.addEventListener("change", function () {
    updateEstimate();
    if (hasResult) setStatus("筛选条件已变更：下方结果对应上一次设置，请重新生成。", "");
  });
  form.addEventListener("input", function () {
    updateEstimate();
  });
  updateEstimate();

  tbody.addEventListener("click", async function (ev) {
    if (!currentResult) return;
    const exploreBtn = ev.target.closest("[data-explore-candidate]");
    if (exploreBtn) {
      const num = exploreBtn.getAttribute("data-explore-candidate");
      const c = (currentResult.candidates || []).find((x) => String(x.candidate_number) === String(num));
      if (c) window.location.href = exploreUrlFor(c.input || {});
      return;
    }
    const row = ev.target.closest("tr[data-rank]");
    if (row) selectCandidate(row.getAttribute("data-rank"), { scroll: false });
  });

  if (btnChart) {
    btnChart.addEventListener("click", function () {
      if (!chartInstance) return;
      const dataUrl = chartInstance.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#FFFFFF" });
      if (!dataUrl) return;
      const meta = (currentResult && currentResult.meta) || {};
      let safeKey = String(meta.rank_by || "rank").replace(/[^a-zA-Z0-9]+/g, "_").replace(/^_+|_+$/g, "");
      if (!safeKey) safeKey = "rank";
      downloadDataUrl(dataUrl, "lnp_screening_" + safeKey + ".png");
      setStatus("已导出候选排序图 PNG。", "is-ok");
    });
  }

  let resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      if (chartInstance) { try { chartInstance.resize(); } catch (e) { /* ignore */ } }
    }, 120);
  });
})();