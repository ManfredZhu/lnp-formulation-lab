/* Evaluate — form handling, input preview, predictions, A/B formulation comparison, share links */
(function () {
  "use strict";
  const { $, $all, escapeHtml, apiRequest, fmtNumber, fmtCompact, statusClass, copyText } = window.LNP;
  const form = $("#evaluate-form");
  if (!form) return;

  const resultPanel = $("#result-panel");
  const resultBody = $("#result-body");
  const abPanel = $("#ab-panel");
  const abBody = $("#ab-body");
  const btnEvaluate = $("#btn-evaluate");
  const btnReset = $("#btn-reset");
  const btnExportPng = $("#btn-export-png");
  const btnShare = $("#btn-share");
  const btnSaveA = $("#btn-save-a");
  const btnCompare = $("#btn-compare");
  const statusEl = $("#composition-sum-status");
  const sumValueEl = $("#composition-sum-value");
  const sumBar = $("#composition-sum-bar");
  const btnNormalize = $("#btn-normalize-composition");
  const staleEl = $("#result-stale");
  const guideProgress = $("#guide-progress");
  const step1Hint = $("#step1-hint");
  const step3Hint = $("#step3-hint");
  const optionalFold = $("#optional-conditions");
  const fieldStatus = $("#evaluate-form-status") || (() => {
    const el = document.createElement("span");
    el.className = "form-status";
    el.id = "evaluate-form-status";
    const actions = form.querySelector(".form-actions");
    if (actions) actions.insertAdjacentElement("afterend", el);
    return el;
  })();

  const SLOT_LABELS = { ionizable: "可电离脂质", helper: "辅助脂质", sterol: "固醇", peg: "PEG-脂质", extra: "额外组分" };
  const FIELD_LABELS = {
    ionizable_lipid: "可电离脂质", ionizable_lipid_mol_pct: "可电离脂质 mol%",
    helper_lipid: "辅助脂质", helper_lipid_mol_pct: "辅助脂质 mol%",
    sterol: "固醇", sterol_mol_pct: "固醇 mol%",
    peg_lipid: "PEG-脂质", peg_lipid_mol_pct: "PEG-脂质 mol%",
    extra_lipid: "额外组分", extra_lipid_mol_pct: "额外组分 mol%", extra_component: "额外组分",
    np_ratio: "N/P 比", buffer_ph: "水相缓冲 pH", flow_rate_ratio: "流速比 (FRR)",
    total_flow_rate: "总流速", total_lipid_conc_mm: "总脂质浓度", mixing_method: "混合方法"
  };
  function fieldLabel(f) { return FIELD_LABELS[f] || f; }
  const SLOT_NAMES = { ionizable: ["ionizable_lipid", "ionizable_lipid_mol_pct"], helper: ["helper_lipid", "helper_lipid_mol_pct"], sterol: ["sterol", "sterol_mol_pct"], peg: ["peg_lipid", "peg_lipid_mol_pct"], extra: ["extra_lipid", "extra_lipid_mol_pct"] };

  function syncExtraPlaceholder() {
    const nameEl = form.querySelector('[data-field="extra_lipid"]');
    const pctEl = form.querySelector('[data-field="extra_lipid_mol_pct"]');
    if (!nameEl || !pctEl) return;
    const chosen = String(nameEl.value || "").trim() !== "";
    pctEl.placeholder = chosen ? "请填 mol%" : "不添加时忽略";
    pctEl.disabled = !chosen;
    if (!chosen) pctEl.value = "";
    if (chosen) pctEl.setAttribute("aria-required", "true"); else pctEl.removeAttribute("aria-required");
  }
  const DIGITS = { "phys:size_nm": 1, "phys:pdi": 3, "phys:ee_pct": 1, "phys:zeta_potential_mv": 2 };
  const MOL_FIELDS = ["ionizable_lipid_mol_pct", "helper_lipid_mol_pct", "sterol_mol_pct", "peg_lipid_mol_pct", "extra_lipid_mol_pct"];

  const fields = $all("[data-field]", form);
  const initialState = {};
  fields.forEach((el) => { initialState[el.dataset.field] = el.value; });

  let lastPayload = null;
  let lastResult = null;
  let savedA = null;
  let resultDone = false;

  function stepEl(n) { return form.querySelector('[data-guide-step="' + n + '"]'); }

  function setStepState(n, state) {
    const el = stepEl(n);
    if (!el) return;
    el.classList.toggle("is-active", state === "active");
    el.classList.toggle("is-done", state === "done");
    const badge = el.querySelector("[data-step-state]");
    if (badge) {
      if (state === "done") badge.textContent = "已完成";
      else if (state === "active") badge.textContent = "进行中";
      else badge.textContent = "待开始";
    }
  }

  function compositionReading() {
    const values = {};
    let sum = 0;
    let count = 0;
    Object.keys(SLOT_NAMES).forEach((slot) => {
      const [nameField, pctField] = SLOT_NAMES[slot];
      const nameEl = form.querySelector('[data-field="' + nameField + '"]');
      const pctEl = form.querySelector('[data-field="' + pctField + '"]');
      const name = nameEl ? String(nameEl.value || "").trim() : "";
      const raw = pctEl ? String(pctEl.value || "").trim() : "";
      const n = raw === "" ? null : Number(raw);
      const validPct = Number.isFinite(n) && n > 0;
      values[slot] = { name: name, pct: validPct ? n : 0, hasPct: validPct };
      if (name) {
        count += 1;
        if (validPct) sum += n;
      }
    });
    return { values: values, sum: Math.round(sum * 100) / 100, count: count };
  }

  function updateLiveFingerprint(reading) {
    Object.keys(reading.values).forEach((slot) => {
      const v = reading.values[slot];
      const seg = form.querySelector('[data-fp-seg="' + slot + '"]');
      if (seg) {
        seg.style.width = Math.max(0, Math.min(100, v.pct)) + "%";
        seg.classList.toggle("is-empty", !(v.pct > 0));
      }
      const nameEl = form.querySelector('[data-fp-name="' + slot + '"]');
      if (nameEl) nameEl.textContent = v.name || ({ ionizable: "可电离", helper: "辅助", sterol: "甾醇", peg: "PEG", extra: "额外" }[slot] || slot);
      const pctEl = form.querySelector('[data-fp-pct="' + slot + '"]');
      if (pctEl) pctEl.textContent = v.hasPct ? fmtCompact(v.pct) + "%" : "—";
    });
    const sumEl = $("#live-fp-sum");
    if (sumEl) sumEl.textContent = reading.count ? fmtCompact(reading.sum) + "%" : "—";
  }

  function updateGuideState() {
    const reading = compositionReading();
    const inRange = reading.sum >= 95 && reading.sum <= 105;
    const step1Ok = reading.count >= 3 && inRange && hasRequiredSlots();
    if (resultDone && !staleEl?.hidden) resultDone = false;
    if (resultDone) {
      setStepState(1, "done");
      setStepState(3, "done");
      if (guideProgress) guideProgress.textContent = "已完成";
      if (step1Hint) step1Hint.textContent = "组成合计 " + fmtCompact(reading.sum) + "%";
      if (step3Hint) step3Hint.textContent = "理化与效力估计已生成";
    } else if (step1Ok) {
      setStepState(1, "done");
      setStepState(3, "active");
      if (guideProgress) guideProgress.textContent = "第 3 步";
      if (step1Hint) step1Hint.textContent = "组成合计 " + fmtCompact(reading.sum) + "%，在容差内";
      if (step3Hint) step3Hint.textContent = "点击右侧按钮开始评估";
    } else {
      setStepState(1, "active");
      setStepState(3, "todo");
      if (guideProgress) guideProgress.textContent = "第 1 步";
      if (!reading.count || reading.count < 3) {
        if (step1Hint) step1Hint.textContent = "至少需要 3 个含 mol% 的脂质组分";
      } else if (!inRange) {
        if (step1Hint) step1Hint.textContent = "当前合计 " + fmtCompact(reading.sum) + "%，可调整或按比例归一到 100%";
      } else {
        if (step1Hint) step1Hint.textContent = "缺少可电离脂质或比例尚未填完整";
      }
      if (step3Hint) step3Hint.textContent = "组成合规后即可评估";
    }
  }

  function activeSlotCount() {
    const reading = compositionReading();
    return Object.values(reading.values).filter((v) => v.name && v.hasPct).length;
  }

  function hasRequiredSlots() {
    const reading = compositionReading();
    return !!reading.values.ionizable.name && activeSlotCount() >= 3;
  }

  function markStale() {
    if (lastResult && staleEl) {
      staleEl.hidden = false;
      resultDone = false;
    }
    updateGuideState();
  }

  function setFieldStatus(msg, cls) {
    fieldStatus.textContent = msg || "";
    fieldStatus.className = "form-status" + (cls ? " " + cls : "");
  }

  function setBadge(el, text, cls) {
    if (!el) return;
    el.textContent = text;
    el.className = "badge " + cls;
  }

  function collectPayload() {
    const out = {};
    fields.forEach((el) => {
      const key = el.dataset.field;
      let raw = el.value;
      if (el.tagName === "SELECT") {
        if (raw !== "") out[key] = raw;
        return;
      }
      if (typeof raw !== "string") return;
      raw = raw.trim();
      if (raw === "") return;
      if (el.type === "number") {
        const n = Number(raw);
        if (Number.isFinite(n)) out[key] = n;
        else out[key] = raw;
      } else {
        out[key] = raw;
      }
    });
    // 额外组分选择“不添加”时，mol% 视为无效输入，不提交给后端
    if (!String(out.extra_lipid || "").trim()) delete out.extra_lipid_mol_pct;
    return out;
  }

  function fillForm(input) {
    fields.forEach((el) => {
      const key = el.dataset.field;
      if (!(key in input)) return;
      const value = input[key];
      if (value === null || value === undefined) return;
      if (el.tagName === "SELECT") {
        const exists = Array.from(el.options).some((o) => o.value === String(value));
        if (exists) el.value = String(value);
      } else {
        el.value = String(value);
      }
    });
    syncExtraPlaceholder();
    updateCompositionMeter();
  }

  function updateCompositionMeter() {
    const reading = compositionReading();
    const vals = MOL_FIELDS.map((name) => {
      const el = form.querySelector('[data-field="' + name + '"]');
      if (!el) return null;
      if (name === "extra_lipid_mol_pct") {
        const extraName = String((form.querySelector('[data-field="extra_lipid"]') || {}).value || "").trim();
        if (!extraName) return null;
      }
      const raw = el.value.trim();
      if (raw === "") return null;
      const n = Number(raw);
      return Number.isFinite(n) && n > 0 ? n : null;
    }).filter((v) => v !== null);
    updateLiveFingerprint(reading);
    const named = Object.keys(reading.values).filter((slot) => reading.values[slot].name && reading.values[slot].hasPct);
    if (!vals.length) {
      sumValueEl.textContent = "—";
      statusEl.textContent = "尚未填写";
      statusEl.className = "meter-status";
      sumBar.style.width = "0%";
      sumBar.className = "meter-fill";
      if (btnNormalize) btnNormalize.hidden = true;
      updateGuideState();
      return;
    }
    const sum = reading.sum;
    sumValueEl.textContent = fmtCompact(sum) + "%";
    sumBar.style.width = Math.max(0, Math.min(100, sum)) + "%";
    if (!named.length) {
      statusEl.textContent = "请选择对应脂质并填写 mol%";
      statusEl.className = "meter-status is-warn";
      sumBar.className = "meter-fill is-warn";
      if (btnNormalize) btnNormalize.hidden = true;
    } else if (Math.abs(sum - 100) <= 1e-6) {
      statusEl.textContent = "恰好 100%";
      statusEl.className = "meter-status is-ok";
      sumBar.className = "meter-fill";
      if (btnNormalize) btnNormalize.hidden = true;
    } else if (sum >= 95 && sum <= 105) {
      statusEl.textContent = "在 100 ± 5% 内（按原值计算）";
      statusEl.className = "meter-status is-warn";
      sumBar.className = "meter-fill is-warn";
      if (btnNormalize) btnNormalize.hidden = true;
    } else {
      statusEl.textContent = "超出 100 ± 5%";
      statusEl.className = "meter-status is-error";
      sumBar.className = "meter-fill is-error";
      if (btnNormalize) btnNormalize.hidden = named.length < 2;
    }
    updateGuideState();
  }

  function normalizeComposition() {
    const reading = compositionReading();
    const entries = Object.keys(SLOT_NAMES).map((slot) => {
      const pair = SLOT_NAMES[slot];
      const v = reading.values[slot];
      return v && v.name && v.hasPct ? { pctField: pair[1], pct: v.pct } : null;
    }).filter(Boolean);
    if (entries.length < 2) return false;
    const total = entries.reduce((acc, e) => acc + e.pct, 0);
    if (!(total > 0)) return false;
    const scaled = entries.map((e) => Object.assign({}, e, {
      val: Math.max(0.01, Math.round((e.pct / total) * 100 * 100) / 100)
    }));
    const diff = Math.round((100 - scaled.reduce((acc, e) => acc + e.val, 0)) * 100) / 100;
    if (Math.abs(diff) > 0) {
      let maxIdx = 0;
      scaled.forEach((e, i) => { if (e.val > scaled[maxIdx].val) maxIdx = i; });
      scaled[maxIdx].val = Math.round((scaled[maxIdx].val + diff) * 100) / 100;
    }
    scaled.forEach((e) => {
      const el = form.querySelector('[data-field="' + e.pctField + '"]');
      if (el) el.value = e.val.toFixed(2);
    });
    markStale();
    clearFieldErrors();
    updateCompositionMeter();
    return true;
  }

  function clearFieldErrors() {
    fields.forEach((el) => {
      el.classList.remove("form-field-error");
      el.removeAttribute("aria-invalid");
    });
  }

  function markFieldErrors(errors) {
    clearFieldErrors();
    (errors || []).forEach((err) => {
      if (!err || !err.field) return;
      const el = form.querySelector('[data-field="' + err.field + '"]');
      if (el) {
        el.classList.add("form-field-error");
        el.setAttribute("aria-invalid", "true");
      }
      if (err.field === "composition") {
        sumBar.classList.add("is-error");
      }
    });
    const first = form.querySelector(".form-field-error");
    if (first) first.focus({ preventScroll: false });
  }

  function domainLabel(status) {
    switch (status) {
      case "in_domain": return "域内";
      case "borderline": return "边界";
      case "out_of_domain": return "域外";
      case "unavailable": return "不可用";
      default: return status || "未知";
    }
  }

  function sensitivityLabel(status) {
    switch (status) {
      case "low": return "低";
      case "medium": return "中";
      case "high": return "高";
      case "unavailable": return "不可用";
      default: return status || "未知";
    }
  }

  function fmtTimestamp(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    const p = (n) => String(n).padStart(2, "0");
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
  }

  function errorText(err) {
    if (!err) return "发生未知错误";
    return err.message || String(err);
  }

  function predDigits(p) { return DIGITS[p.target_key] != null ? DIGITS[p.target_key] : 2; }

  const RESULT_ICONS = {
    "phys:size_nm": ["ruler", "tone-green", '<path d="M3.5 16.5 16.5 3.5l4 4-13 13-4-4Z"/><path d="m7 12 1.8 1.8M9.8 9.2l1.8 1.8M12.6 6.4l1.8 1.8"/>'],
    "phys:pdi": ["scatter", "tone-teal", '<circle cx="8" cy="15" r="2"/><circle cx="15" cy="8" r="2"/><circle cx="16.5" cy="15.5" r="1.3"/><circle cx="7.5" cy="7.5" r="1.1"/>'],
    "phys:ee_pct": ["package", "tone-amber", '<path d="M4.5 8.2 12 4l7.5 4.2v7.6L12 20l-7.5-4.2V8.2Z"/><path d="M4.5 8.2 12 12.4l7.5-4.2M12 12.4V20"/>'],
    "phys:zeta_potential_mv": ["zap", "tone-violet", '<path d="M13.2 3 5.5 13.5h5.2L10.8 21l7.7-10.5h-5.2L13.2 3Z"/>'],
    "rlu:in_vitro": ["flask", "tone-green", '<path d="M9 3h6M10 3v6l-5.2 9A2 2 0 0 0 6.6 21h10.8a2 2 0 0 0 1.8-3L14 9V3"/><path d="M8.2 15h7.6"/>'],
    "rlu:im": ["syringe", "tone-amber", '<path d="m14 4 6 6M17 7l-9.5 9.5-3 1 1-3L15 5"/><path d="m12 8 4 4M8.5 11.5l4 4"/>'],
    "rlu:iv": ["drop", "tone-violet", '<path d="M12 3.5c3 4 6 6.7 6 10.5a6 6 0 0 1-12 0c0-3.8 3-6.5 6-10.5Z"/>'],
    "rlu:sc": ["pin", "tone-teal", '<path d="M12 21s6-5.2 6-11a6 6 0 1 0-12 0c0 5.8 6 11 6 11Z"/><circle cx="12" cy="10" r="2.2"/>'],
    "family:silencing": ["scissors", "tone-teal", '<circle cx="6.5" cy="7" r="2.5"/><circle cx="6.5" cy="17" r="2.5"/><path d="M8.6 8.5 20 17M8.6 15.5 20 7"/>'],
    "family:functional#humoral": ["shield", "tone-amber", '<path d="M12 3.5 19 6v5.5c0 4.3-2.8 7.4-7 9-4.2-1.6-7-4.7-7-9V6l7-2.5Z"/><path d="M12 8v5M9.5 10.5h5"/>'],
    "family:functional#cellular": ["cells", "tone-violet", '<circle cx="8" cy="9" r="2.6"/><circle cx="16" cy="8" r="2"/><circle cx="15" cy="16" r="2.6"/><circle cx="7.5" cy="16" r="1.8"/>']
  };

  function resultTargetIcon(key) {
    const item = RESULT_ICONS[key];
    if (!item) return "";
    return '<span class="result-target-icon ' + item[1] + '" aria-hidden="true"><svg class="ui-icon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + item[2] + '</svg></span>';
  }

  function renderPredictionCard(p) {
    const ic = p.input_completeness || {};
    const st = p.stability || {};
    const dm = p.domain || {};
    const digits = predDigits(p);
    const valueText = fmtNumber(p.value, digits);
    const filled = ic.auto_filled || [];
    const filledHtml = filled.length
      ? filled.map((f) => '<span class="field-chip" title="' + escapeHtml(f.source || "") + '">' + escapeHtml(f.field) + '=' + escapeHtml(fmtCompact(f.value)) + '</span>').join("")
      : '<span class="muted">无（全部字段均为显式输入）</span>';
    const stStatus = st.status || "unavailable";
    const domainHtml = (dm.flags || []).length
      ? '<ul class="plain-list" style="margin:6px 0 0">' + dm.flags.map((f) => '<li>' + escapeHtml(f.message || f.code || "") + '</li>').join("") + '</ul>'
      : "";
    const sensFields = (st.fields || []).slice(0, 5);
    const sensHtml = sensFields.length
      ? '<table class="ab-table"><thead><tr><th>扰动字段</th><th>范围（低 → 高）</th><th>预测（低 → 高）</th><th>spread / IQR</th><th>级别</th></tr></thead><tbody>' + sensFields.map((f) => '<tr><td>' + escapeHtml(f.field) + '</td><td>' + escapeHtml(fmtCompact(f.low)) + ' → ' + escapeHtml(fmtCompact(f.high)) + '</td><td>' + escapeHtml(fmtCompact(f.prediction_low)) + ' → ' + escapeHtml(fmtCompact(f.prediction_high)) + '</td><td>' + escapeHtml(fmtNumber(f.normalized_spread, 2)) + '×</td><td><span class="evidence-chip ' + statusClass(f.level) + '">' + escapeHtml(sensitivityLabel(f.level)) + '</span></td></tr>').join("") + '</tbody></table><p class="footnote">' + escapeHtml(st.interpretation || "单变量扰动仅表示输入敏感性，不是置信区间。") + '</p>'
      : '<p class="muted">未包含敏感性诊断。</p>';

    const zetaNoteHtml = p.target_key === "phys:zeta_potential_mv"
      ? '<p class="result-target-note">Zeta 受仪器、缓冲液和制样影响，水测与缓冲液测结果可不同。</p>'
      : "";
    return '<div class="result-target">' +
      '<div class="result-target-head"><span class="result-target-name">' + resultTargetIcon(p.target_key) + escapeHtml(p.label || p.target_key) + '</span></div>' +
      '<div class="result-target-value">' + escapeHtml(valueText) + '<small>' + escapeHtml(p.unit || "") + '</small></div>' +
      '<div class="evidence-chips">' +
        '<span class="evidence-chip ' + statusClass(dm.status) + '">适用域 <b>' + escapeHtml(domainLabel(dm.status)) + '</b></span>' +
        '<span class="evidence-chip ' + statusClass(stStatus) + '">敏感性 <b>' + escapeHtml(sensitivityLabel(stStatus)) + '</b></span>' +
      '</div>' +
      zetaNoteHtml +
      '<details><summary>查看四维证据、补齐与限制</summary>' +
        '<div class="evidence-chips" style="margin-bottom:8px">' +
          '<span class="evidence-chip">输入完整度 <b>' + escapeHtml(ic.supplied_model_fields == null ? "—" : ic.supplied_model_fields) + '/' + escapeHtml(ic.model_feature_count == null ? "—" : ic.model_feature_count) + '</b>，自动补齐 <b>' + escapeHtml(ic.auto_filled_count == null ? "—" : ic.auto_filled_count) + '</b></span>' +
          '<span class="evidence-chip ' + statusClass(stStatus) + '">敏感性 <b>' + escapeHtml(sensitivityLabel(stStatus)) + '</b>，' + escapeHtml(fmtNumber(st.max_normalized_spread, 2)) + '× IQR</span>' +
          '<span class="evidence-chip ' + statusClass(dm.status) + '">适用域 <b>' + escapeHtml(domainLabel(dm.status)) + '</b>，D=' + escapeHtml(fmtNumber(dm.distance, 2)) + '</span>' +
        '</div>' +
        '<p><strong>自动补齐字段：</strong></p><div class="field-list">' + filledHtml + '</div>' +
        '<p class="footnote">适用域阈值：q95=' + escapeHtml(fmtCompact((dm.thresholds || {}).in_domain_max)) + '，q99=' + escapeHtml(fmtCompact((dm.thresholds || {}).borderline_max)) + '；D=' + escapeHtml(fmtNumber(dm.distance, 3)) + '。域诊断不是准确率保证。</p>' +
        domainHtml +
        '<p class="footnote"><strong>敏感性诊断（非预测区间）：</strong>' + escapeHtml(st.summary || "") + '</p>' + sensHtml +
      '</details>' +
      '</div>';
  }

  function renderEfficacyCard(item) {
    if (!item.available) {
      return '<div class="result-target efficacy-card efficacy-unavailable">' +
        '<div class="result-target-head"><span class="result-target-name">' + resultTargetIcon(item.target_key) + escapeHtml(item.label || "") + '</span><span class="badge badge-soft">数据不足</span></div>' +
        '<p class="footnote">' + escapeHtml(item.reason || "数据不足，未训练") + '</p>' +
      '</div>';
    }
    const num = Number(item.value);
    const hasVal = Number.isFinite(num);
    const isSilencing = item.target_key === "family:silencing";
    let mainTxt = "—";
    let unitTxt = isSilencing ? "敲低" : "同文献中位";
    let readTxt = "";
    if (hasVal) {
      if (isSilencing) {
        if (num >= 0) {
          const knock = (1 - Math.pow(10, -num)) * 100;
          mainTxt = (knock >= 99.5 ? ">99" : fmtNumber(knock, 0)) + "%";
          readTxt = "0% = 对照，越高越强";
        } else {
          readTxt = "预测弱于对照，超出可解释范围（外推异常）";
        }
      } else {
        const fold = Math.pow(10, num);
        const foldTxt = fold >= 10 ? fmtNumber(fold, 0) : fmtNumber(fold, 2);
        mainTxt = foldTxt + "×";
        const pct = (fold - 1) * 100;
        if (Math.abs(pct) < 0.5) readTxt = "接近同文献中位";
        else readTxt = "比同文献中位" + (pct > 0 ? "高 " : "低 ") + fmtNumber(Math.abs(pct), 0) + "%";
      }
    }
    const readHtml = readTxt ? '<p class="efficacy-read">' + escapeHtml(readTxt) + '</p>' : "";
    return '<div class="result-target efficacy-card">' +
      '<div class="result-target-head"><span class="result-target-name">' + resultTargetIcon(item.target_key) + escapeHtml(item.label || "") + '</span><span class="badge badge-soft">研究性</span></div>' +
      '<div class="result-target-value">' + escapeHtml(mainTxt) + '<small>' + escapeHtml(unitTxt) + '</small></div>' +
      readHtml +
    '</div>';
  }

  function renderEfficacy(list, result) {
    const sec = document.getElementById("efficacy-section");
    const body = document.getElementById("efficacy-body");
    if (!sec || !body) return;
    const items = list || [];
    if (!items.length) {
      sec.hidden = true;
      body.innerHTML = "";
      return;
    }
    const oldNote = sec.querySelector(".efficacy-extra-note");
    if (oldNote) oldNote.remove();
    const norm = (result && result.input_preview && result.input_preview.input_normalized) || {};
    const extraName = String(norm.extra_lipid || "").trim();
    if (extraName) {
      const extraPct = norm.extra_lipid_mol_pct;
      const note = document.createElement("p");
      note.className = "efficacy-extra-note";
      note.textContent = "本次含额外组分 " + extraName + (extraPct == null ? "" : " " + fmtCompact(extraPct) + "%") + "：体外表达、静脉表达研究性模型已使用该特征；其余目标未纳入。";
      sec.insertBefore(note, body);
    }
    body.innerHTML = items.map(renderEfficacyCard).join("");
    sec.hidden = false;
  }

  function renderResult(result) {
    lastResult = result;
    resultDone = true;
    if (staleEl) staleEl.hidden = true;
    const record = result.prediction_record || {};
    const preds = result.predictions || [];
    const stamp = fmtTimestamp(record.created_at);
    let html = stamp ? '<div class="result-meta"><span class="cell-meta">' + escapeHtml(stamp) + '</span></div>' : '';
    html += '<div class="result-targets">' + preds.map(renderPredictionCard).join("") + '</div>';
    resultBody.innerHTML = html;
    renderEfficacy(result.exploratory_efficacy || [], result);
    resultPanel.hidden = false;
    const placeholder = document.getElementById("result-placeholder");
    if (placeholder) placeholder.hidden = true;
    if (btnExportPng) btnExportPng.disabled = false;
    btnShare.disabled = false;
    btnSaveA.disabled = false;
    btnCompare.disabled = !savedA;
    if (result.unavailable_targets && result.unavailable_targets.length) {
      setFieldStatus("部分目标不可用：" + result.unavailable_targets.map((x) => x.target_key).join("、"), "is-error");
    }
    updateGuideState();
  }

  form.addEventListener("submit", async function (ev) {
    ev.preventDefault();
    const payload = collectPayload();
    lastPayload = payload;
    btnEvaluate.disabled = true;
    const original = btnEvaluate.innerHTML;
    btnEvaluate.innerHTML = '<span class="loading" aria-hidden="true"></span> 评估中…';
    try {
      const res = await apiRequest("/api/v1/evaluate", { method: "POST", body: { input: payload, options: { include_sensitivity: true } } });
      const result = res.data;
      lastPayload = result.input_preview ? { ...(result.input_preview.input_raw || payload) } : payload;
      renderResult(result);
      resultPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      if (err.details && Array.isArray(err.details.errors)) markFieldErrors(err.details.errors);
      setFieldStatus("评估失败：" + errorText(err), "is-error");
      if (err.details && Array.isArray(err.details.errors) && err.details.errors.length) {
        const extra = err.details.errors.slice(0, 3).map((e) => (e.field ? e.field + "：" : "") + (e.message || "")).join("；");
        if (extra) setFieldStatus("评估失败：" + extra, "is-error");
      }
    } finally {
      btnEvaluate.disabled = false;
      btnEvaluate.innerHTML = original;
    }
  });

  btnReset.addEventListener("click", function () {
    fields.forEach((el) => {
      if (el.dataset.field in initialState) el.value = initialState[el.dataset.field];
    });
    clearFieldErrors();
    syncExtraPlaceholder();
    lastResult = null;
    lastPayload = null;
    resultDone = false;
    if (staleEl) staleEl.hidden = true;
    resultPanel.hidden = true;
    const resetPlaceholder = document.getElementById("result-placeholder");
    if (resetPlaceholder) resetPlaceholder.hidden = false;
    abPanel.hidden = true;
    if (btnExportPng) btnExportPng.disabled = true;
    btnShare.disabled = true;
    btnSaveA.disabled = true;
    btnCompare.disabled = true;
    updateCompositionMeter();
  });

  fields.forEach((el) => {
    el.addEventListener("input", markStale);
    el.addEventListener("change", markStale);
  });

  const btnToggleOptional = $("#btn-toggle-optional");
  if (btnToggleOptional && optionalFold) {
    btnToggleOptional.addEventListener("click", function () {
      optionalFold.open = !optionalFold.open;
      btnToggleOptional.textContent = optionalFold.open ? "收起" : "调整";
      if (optionalFold.open) optionalFold.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
    optionalFold.addEventListener("toggle", function () {
      btnToggleOptional.textContent = optionalFold.open ? "收起" : "调整";
    });
  }

  MOL_FIELDS.forEach((name) => {
    const el = form.querySelector('[data-field="' + name + '"]');
    if (el) el.addEventListener("input", updateCompositionMeter);
  });

  if (btnNormalize) btnNormalize.addEventListener("click", normalizeComposition);

  $all("select[data-field]", form).forEach((el) => {
    el.addEventListener("change", function () {
      updateCompositionMeter();
      });
  });

  function compositionText() {
    const source = (lastResult && lastResult.input_preview && lastResult.input_preview.input_raw) || lastPayload || {};
    const parts = [];
    Object.keys(SLOT_NAMES).forEach((slot) => {
      const [nameField, pctField] = SLOT_NAMES[slot];
      const name = String(source[nameField] || "").trim();
      const pct = Number(source[pctField]);
      if (name && Number.isFinite(pct) && pct > 0) parts.push(name + " " + fmtCompact(pct) + "%");
    });
    return parts.length ? parts.join(" · ") : "未记录脂质组成";
  }

  function roundRectPath(ctx, x, y, w, h, r) {
    const rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  }

  function canvasPill(ctx, text, rightX, y, options) {
    const o = options || {};
    ctx.font = (o.weight || 600) + " " + (o.size || 14) + "px " + (o.family || '"Avenir Next", "PingFang SC", sans-serif');
    const w = ctx.measureText(text).width + 24;
    const h = o.height || 28;
    const x = rightX - w;
    roundRectPath(ctx, x, y, w, h, h / 2);
    ctx.fillStyle = o.bg || "#FAF1DF";
    ctx.fill();
    ctx.fillStyle = o.fg || "#7A4E12";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, x + w / 2, y + h / 2 + 1);
    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";
    return w;
  }

  function drawWrappedText(ctx, text, x, y, maxWidth, lineHeight) {
    let source = String(text || "");
    if (window.LNPI18N && window.LNPI18N.translateString) source = window.LNPI18N.translateString(source);
    const chars = Array.from(source);
    let line = "";
    let cursorY = y;
    chars.forEach((ch) => {
      const test = line + ch;
      if (line && ctx.measureText(test).width > maxWidth) {
        ctx.fillText(line, x, cursorY);
        cursorY += lineHeight;
        line = ch;
      } else {
        line = test;
      }
    });
    if (line) {
      ctx.fillText(line, x, cursorY);
      cursorY += lineHeight;
    }
    return cursorY;
  }

  function efficacyCanvasDisplay(item) {
    const num = Number(item.value);
    const hasVal = Number.isFinite(num);
    const isSilencing = item.target_key === "family:silencing";
    let mainTxt = "—";
    let unitTxt = isSilencing ? "敲低" : "同文献中位";
    let readTxt = "";
    if (hasVal) {
      if (isSilencing) {
        if (num >= 0) {
          const knock = (1 - Math.pow(10, -num)) * 100;
          mainTxt = (knock >= 99.5 ? ">99" : fmtNumber(knock, 0)) + "%";
          readTxt = "0% = 对照，越高越强";
        } else {
          readTxt = "预测弱于对照，超出可解释范围";
        }
      } else {
        const fold = Math.pow(10, num);
        mainTxt = (fold >= 10 ? fmtNumber(fold, 0) : fmtNumber(fold, 2)) + "×";
        const pct = (fold - 1) * 100;
        if (Math.abs(pct) < 0.5) readTxt = "接近同文献中位";
        else readTxt = "比同文献中位" + (pct > 0 ? "高 " : "低 ") + fmtNumber(Math.abs(pct), 0) + "%";
      }
    }
    return { mainTxt: mainTxt, unitTxt: unitTxt, readTxt: readTxt };
  }

  function exportResultPng() {
    if (!lastResult || !lastResult.prediction_record) return;
    const record = lastResult.prediction_record;
    const preds = lastResult.predictions || [];
    const effs = lastResult.exploratory_efficacy || [];
    if (!preds.length && !effs.length) return;
    const W = 1200;
    const M = 28;
    const PAD = 56;
    const contentX = M + PAD;
    const contentW = W - 2 * (M + PAD);
    const cols = 2;
    const gap = 20;
    const tileW = (contentW - gap) / 2;
    const tileH = 176;
    const effTileH = 136;

    const physTitleY = 332;
    const physTop = physTitleY + 16;
    const physRows = Math.ceil(preds.length / cols);
    const physBottom = preds.length ? physTop + physRows * tileH + (physRows - 1) * gap : physTitleY;
    const effTitleY = physBottom + 34;
    const effTop = effTitleY + 16;
    const effRows = Math.ceil(effs.length / cols);
    const effBottom = effs.length ? effTop + effRows * effTileH + (effRows - 1) * gap : effTitleY;
    const noteTop = effBottom + 30;
    const noteH = 112;
    const metaTop = noteTop + noteH + 34;
    const H = metaTop + 54 + M;

    const canvas = document.createElement("canvas");
    const scale = 2;
    canvas.width = W * scale;
    canvas.height = H * scale;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.scale(scale, scale);
    const sans = '"Avenir Next", "PingFang SC", "Helvetica Neue", sans-serif';
    const serif = 'Georgia, "Songti SC", "STSong", serif';
    const mono = '"SF Mono", Menlo, Consolas, monospace';
    const ink = "#16201C";
    const green = "#14503F";
    const muted = "#667069";

    ctx.fillStyle = "#F2F4F0";
    ctx.fillRect(0, 0, W, H);
    roundRectPath(ctx, M, M, W - 2 * M, H - 2 * M, 18);
    ctx.fillStyle = "#FFFFFF";
    ctx.fill();
    ctx.strokeStyle = "#DCE3DE";
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";
    ctx.fillStyle = green;
    ctx.font = "700 18px " + sans;
    ctx.fillText("LNP Formulation Lab", contentX, 88);
    ctx.fillStyle = muted;
    ctx.font = "400 14px " + sans;
    ctx.fillText("LNP配方研究 · 评估结果", contentX + 194, 88);
    canvasPill(ctx, "仅供参考", contentX + contentW, 66, { size: 14, height: 30 });

    ctx.fillStyle = ink;
    ctx.font = "700 42px " + sans;
    ctx.fillText("配方评估结果", contentX, 144);
    const stamp = fmtTimestamp(record.created_at);
    ctx.fillStyle = muted;
    ctx.font = "400 14px " + sans;
    ctx.fillText(stamp ? "生成时间 " + stamp : "", contentX, 178);

    ctx.strokeStyle = "#DCE3DE";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(contentX, 202);
    ctx.lineTo(contentX + contentW, 202);
    ctx.stroke();

    ctx.fillStyle = green;
    ctx.font = "700 13px " + sans;
    ctx.fillText("输入组成", contentX, 234);
    ctx.fillStyle = ink;
    ctx.font = "500 20px " + sans;
    drawWrappedText(ctx, compositionText(), contentX, 266, contentW, 28);

    function drawCardBase(x, y, h) {
      roundRectPath(ctx, x, y, tileW, h, 14);
      ctx.fillStyle = "#F8FAF7";
      ctx.fill();
      ctx.strokeStyle = "#DCE3DE";
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.fillStyle = green;
      roundRectPath(ctx, x, y + 18, 4, h - 36, 2);
      ctx.fill();
    }

    if (preds.length) {
      ctx.fillStyle = green;
      ctx.font = "700 14px " + sans;
      ctx.fillText("理化性质", contentX, physTitleY);
      preds.forEach((p, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        const x = contentX + col * (tileW + gap);
        const y = physTop + row * (tileH + gap);
        drawCardBase(x, y, tileH);

        ctx.fillStyle = ink;
        ctx.font = "600 20px " + sans;
        ctx.fillText(p.label || p.target_key || "目标", x + 24, y + 40);

        ctx.fillStyle = ink;
        ctx.font = "700 46px " + serif;
        const valueText = fmtNumber(p.value, predDigits(p));
        ctx.fillText(valueText, x + 24, y + 106);
        const valueW = ctx.measureText(valueText).width;
        ctx.fillStyle = muted;
        ctx.font = "500 18px " + sans;
        const unitText = String(p.unit || "").trim();
        if (unitText && unitText !== "—" && unitText !== "-") ctx.fillText(unitText, x + 24 + valueW + 8, y + 106);

        const dm = p.domain || {};
        const st = p.stability || {};
        ctx.fillStyle = "#3F4B44";
        ctx.font = "500 15px " + sans;
        ctx.fillText("适用域：" + domainLabel(dm.status) + "　敏感性：" + sensitivityLabel(st.status || "unavailable"), x + 24, y + 142);
      });
    }

    if (effs.length) {
      ctx.fillStyle = green;
      ctx.font = "700 14px " + sans;
      ctx.fillText("效力研究性估计", contentX, effTitleY);
      effs.forEach((item, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        const x = contentX + col * (tileW + gap);
        const y = effTop + row * (effTileH + gap);
        drawCardBase(x, y, effTileH);

        ctx.fillStyle = ink;
        ctx.font = "600 19px " + sans;
        ctx.fillText(item.label || item.target_key || "效力目标", x + 24, y + 38);
        canvasPill(ctx, item.available ? "研究性" : "数据不足", x + tileW - 20, y + 16, {
          size: 12, height: 24, bg: "#E9ECE6", fg: "#46544C"
        });

        if (!item.available) {
          ctx.fillStyle = muted;
          ctx.font = "700 38px " + serif;
          ctx.fillText("—", x + 24, y + 88);
          ctx.font = "400 14px " + sans;
          ctx.fillText("数据不足，未训练", x + 24, y + 118);
          return;
        }
        const disp = efficacyCanvasDisplay(item);
        ctx.fillStyle = ink;
        ctx.font = "700 44px " + serif;
        ctx.fillText(disp.mainTxt, x + 24, y + 88);
        const mainW = ctx.measureText(disp.mainTxt).width;
        ctx.fillStyle = muted;
        ctx.font = "500 16px " + sans;
        ctx.fillText(disp.unitTxt, x + 24 + mainW + 8, y + 88);
        if (disp.readTxt) {
          ctx.fillStyle = "#3F4B44";
          ctx.font = "400 14px " + sans;
          ctx.fillText(disp.readTxt, x + 24, y + 118);
        }
      });
    }

    roundRectPath(ctx, contentX, noteTop, contentW, noteH, 12);
    ctx.fillStyle = "#FAF1DF";
    ctx.fill();
    ctx.fillStyle = "#C09A45";
    roundRectPath(ctx, contentX, noteTop + 14, 4, noteH - 28, 2);
    ctx.fill();
    ctx.fillStyle = "#6B4A12";
    ctx.font = "700 14px " + sans;
    ctx.fillText("结果仅供参考", contentX + 24, noteTop + 32);
    ctx.font = "400 15px " + sans;
    drawWrappedText(ctx, "包封率已有一定候选排序能力但逐折波动较大，粒径、PDI、Zeta 信号较弱；效力为研究性估计，仅用于探索排序。预测值不能替代实测，不能作为定量结论或预测区间。", contentX + 24, noteTop + 58, contentW - 48, 24);

    ctx.fillStyle = muted;
    ctx.font = "400 12px " + sans;
    ctx.fillText("导出来自 LNP Formulation Lab；含当前输入、4 项理化与效力参考。", contentX, metaTop);
    ctx.font = "400 12px " + mono;
    ctx.fillText("导出时间 " + fmtTimestamp(new Date().toISOString()), contentX, metaTop + 22);

    const filename = "lnp_evaluation_" + new Date().toISOString().slice(0, 10) + ".png";
    const trigger = (href, revoke) => {
      const a = document.createElement("a");
      a.href = href;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      if (revoke) setTimeout(() => URL.revokeObjectURL(href), 1500);
    };
    if (canvas.toBlob) {
      canvas.toBlob((blob) => {
        if (!blob) {
          trigger(canvas.toDataURL("image/png"), false);
        } else {
          trigger(URL.createObjectURL(blob), true);
        }
      }, "image/png");
    } else {
      trigger(canvas.toDataURL("image/png"), false);
    }
  }

  if (btnExportPng) btnExportPng.addEventListener("click", exportResultPng);

  function b64urlEncode(str) {
    const bytes = new TextEncoder().encode(str);
    let bin = "";
    bytes.forEach((b) => { bin += String.fromCharCode(b); });
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }
  function b64urlDecode(s) {
    let b = s.replace(/-/g, "+").replace(/_/g, "/");
    while (b.length % 4) b += "=";
    const bin = atob(b);
    const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
    return new TextDecoder().decode(bytes);
  }

  btnShare.addEventListener("click", async function () {
    if (!lastPayload) return;
    const snapshot = { v: 1, input: lastPayload };
    const encoded = b64urlEncode(JSON.stringify(snapshot));
    const url = window.location.origin + "/evaluate#share=" + encoded;
    const ok = await copyText(url);
    const original = btnShare.textContent;
    btnShare.textContent = ok ? "分享链接已复制" : "复制失败";
    setTimeout(() => { btnShare.textContent = original; }, 1800);
  });

  // Load shared fragment if present; never auto-sent from URL to server.
  (async function loadSharedFragment() {
    const hash = window.location.hash || "";
    if (!hash.startsWith("#share=")) return;
    try {
      const raw = hash.slice("#share=".length);
      const obj = JSON.parse(b64urlDecode(raw));
      const inp = obj && obj.input;
      if (!inp || typeof inp !== "object") throw new Error("分享片段缺少 input 对象");
      fillForm(inp);
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      updateGuideState();
    } catch (err) {
      setFieldStatus("分享片段无法解析，请确认链接完整。", "is-error");
    }
  })();

  function renderABError(err) {
    abPanel.hidden = false;
    let detail = errorText(err);
    if (err && err.details && Array.isArray(err.details.errors) && err.details.errors.length) {
      detail = err.details.errors.map((e) => (e.field ? fieldLabel(e.field) + "：" : "") + (e.message || "")).join("；");
    }
    abBody.innerHTML = '<div class="callout callout-error" style="margin:0"><strong>无法比较</strong><p>' + escapeHtml(detail) + '</p></div>';
  }

  function abChangedText(c, value) {
    if (c.field === "extra_component" && value && typeof value === "object") {
      if (!value.name) return "未添加";
      return String(value.name) + (value.mol_pct == null ? "" : " " + fmtCompact(value.mol_pct) + "%");
    }
    return fmtCompact(value);
  }

  function efficacyCompareDisplay(targetKey, val) {
    const num = Number(val);
    if (!Number.isFinite(num)) return "—";
    if (targetKey === "family:silencing") {
      if (num < 0) return "外推异常";
      const knock = (1 - Math.pow(10, -num)) * 100;
      return (knock >= 99.5 ? ">99" : fmtNumber(knock, 0)) + "%";
    }
    const fold = Math.pow(10, num);
    return (fold >= 10 ? fmtNumber(fold, 0) : fmtNumber(fold, 2)) + "×";
  }

  function efficacyCompareChange(targetKey, a, b) {
    const va = Number(a), vb = Number(b);
    if (!Number.isFinite(va) || !Number.isFinite(vb)) return "—";
    if (targetKey === "family:silencing") {
      if (va < 0 || vb < 0) return "—";
      const ka = (1 - Math.pow(10, -va)) * 100;
      const kb = (1 - Math.pow(10, -vb)) * 100;
      const diff = kb - ka;
      if (Math.abs(diff) < 0.5) return "≈0 个百分点";
      return (diff > 0 ? "+" : "") + fmtNumber(diff, 0) + " 个百分点";
    }
    const pct = (Math.pow(10, vb - va) - 1) * 100;
    if (Math.abs(pct) < 0.5) return "≈0%";
    return (pct > 0 ? "+" : "") + fmtNumber(pct, 0) + "%";
  }

  function renderAB(result) {
    abPanel.hidden = false;
    const changed = result.changed_fields || [];
    const rows = result.rows || [];
    const effRows = result.exploratory_efficacy_rows || [];
    const abHidden = new Set(["molecular_weight", "pka", "xlogp3_aa"]);
    const shownChanged = changed.filter((c) => !abHidden.has(c.field));
    let html = '<div class="result-meta">' +
      (result.same_model_versions ? '<span class="badge badge-ok">同一模型与输入口径</span>' : '<span class="badge badge-warn">模型或输入口径不一致</span>') + '</div>';
    if (shownChanged.length) {
      html += '<p class="small"><strong>变化字段：</strong>' + shownChanged.map((c) => {
        let txt = fieldLabel(c.field) + "：" + abChangedText(c, c.case_a) + " → " + abChangedText(c, c.case_b);
        if (c.composition_rescaled) txt += "（基础脂质按比例缩放）";
        return '<span class="field-chip" title="' + escapeHtml(c.field) + '">' + escapeHtml(txt) + '</span>';
      }).join(" ") + '</p>';
    } else {
      html += '<p class="small">A 与 B 配方一致，未检测到字段差异。</p>';
    }
    html += '<table class="ab-table"><thead><tr><th>目标</th><th>A</th><th>B</th><th>Δ (B − A)</th><th>相对变化</th><th>适用域 A → B</th></tr></thead><tbody>';
    rows.forEach((r) => {
      const digits = DIGITS[r.target_key] != null ? DIGITS[r.target_key] : 2;
      const rel = r.relative_change_pct == null ? "—" : (r.relative_change_pct >= 0 ? "+" : "") + fmtNumber(r.relative_change_pct, 1) + "%";
      const delta = (r.delta > 0 ? "+" : "") + fmtNumber(r.delta, digits);
      html += '<tr><td>' + escapeHtml(r.label || r.target_key) + ' <small>(' + escapeHtml(r.unit || "") + ')</small></td>' +
        '<td>' + escapeHtml(fmtNumber(r.value_a, digits)) + '</td>' +
        '<td>' + escapeHtml(fmtNumber(r.value_b, digits)) + '</td>' +
        '<td class="ab-change">' + escapeHtml(delta) + '</td>' +
        '<td>' + escapeHtml(rel) + '</td>' +
        '<td><span class="evidence-chip ' + statusClass(r.domain_a) + '">' + escapeHtml(domainLabel(r.domain_a)) + '</span> → <span class="evidence-chip ' + statusClass(r.domain_b) + '">' + escapeHtml(domainLabel(r.domain_b)) + '</span></td></tr>';
    });
    html += '</tbody></table>';
    if (effRows.length) {
      html += '<div class="ab-efficacy-block"><h3>效力研究性估计 <span class="badge badge-soft">仅供参考</span></h3>' +
        '<table class="ab-table"><thead><tr><th>目标</th><th>A</th><th>B</th><th>B 相对 A</th></tr></thead><tbody>';
      effRows.forEach((r) => {
        html += '<tr><td>' + escapeHtml(r.label || r.target_key) + '</td>' +
          '<td>' + escapeHtml(efficacyCompareDisplay(r.target_key, r.value_a)) + '</td>' +
          '<td>' + escapeHtml(efficacyCompareDisplay(r.target_key, r.value_b)) + '</td>' +
          '<td class="ab-change">' + escapeHtml(efficacyCompareChange(r.target_key, r.value_a, r.value_b)) + '</td></tr>';
      });
      html += '</tbody></table>' +
        '<p class="footnote">效力为研究性估计，未达可靠预测标准，仅供参考，不参与正式预测与决策；部分目标的研究性模型未纳入额外组分特征。</p></div>';
    }
    (result.warnings || []).forEach((w) => {
      if (effRows.length && w.includes("效力对比为研究性估计")) return;
      html += '<p class="footnote">' + escapeHtml(w) + '</p>';
    });
    abBody.innerHTML = html;
  }

  btnSaveA.addEventListener("click", function () {
    if (!lastPayload) return;
    savedA = JSON.parse(JSON.stringify(lastPayload));
    btnCompare.disabled = !lastResult;
  });

  btnCompare.addEventListener("click", async function () {
    if (!savedA) {
      setFieldStatus("请先对一个配方点击“保存为 A”。", "is-error");
      return;
    }
    if (!lastPayload || !lastResult) {
      setFieldStatus("请先评估当前 B 配方。", "is-error");
      return;
    }
    btnCompare.disabled = true;
    try {
      const res = await apiRequest("/api/v1/compare", { method: "POST", body: { case_a: savedA, case_b: lastPayload } });
      renderAB(res.data);
      abPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      renderABError(err);
    } finally {
      btnCompare.disabled = false;
    }
  });

  updateCompositionMeter();
  syncExtraPlaceholder();
  const extraSelectEl = form.querySelector('[data-field="extra_lipid"]');
  if (extraSelectEl) extraSelectEl.addEventListener("change", syncExtraPlaceholder);
})();