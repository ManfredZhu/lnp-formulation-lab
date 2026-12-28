/* LNP Formulation Lab — shared front-end utilities */
(function () {
  "use strict";

  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  async function apiRequest(url, options = {}) {
    const opts = Object.assign({ method: "GET", headers: {} }, options);
    opts.headers = Object.assign({ Accept: "application/json" }, opts.headers);
    if (opts.body && typeof opts.body !== "string") {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    let resp;
    try {
      resp = await fetch(url, opts);
    } catch (err) {
      const e = new Error("网络请求失败，请检查连接后重试。");
      e.code = "NETWORK_ERROR";
      e.details = null;
      throw e;
    }
    let payload = null;
    const text = await resp.text();
    try { payload = text ? JSON.parse(text) : null; } catch (err) { payload = null; }
    if (!resp.ok) {
      const info = (payload && payload.error) || {};
      const e = new Error(info.message || `请求失败（HTTP ${resp.status}）`);
      e.status = resp.status;
      e.code = info.code || "HTTP_" + resp.status;
      e.details = info.details || null;
      e.requestId = info.request_id || "";
      throw e;
    }
    if (!payload || typeof payload !== "object") {
      const e = new Error("服务器返回了无法解析的响应。");
      e.code = "INVALID_RESPONSE";
      throw e;
    }
    return payload;
  }

  function fmtNumber(value, digits = 2) {
    if (value === null || value === undefined || value === "") return "—";
    const n = Number(value);
    if (!Number.isFinite(n)) return String(value);
    if (Number.isInteger(n) && digits === 0) return String(n);
    return n.toFixed(digits);
  }

  function fmtCompact(value) {
    if (value === null || value === undefined || value === "") return "—";
    const n = Number(value);
    if (!Number.isFinite(n)) return String(value);
    if (Number.isInteger(n)) return String(n);
    return String(Number(n.toFixed(4)));
  }

  function statusClass(status) {
    switch (status) {
      case "in_domain": return "chip-ok";
      case "borderline": return "chip-warn";
      case "out_of_domain": return "chip-error";
      case "Ready": return "chip-ok";
      case "Limited": return "chip-warn";
      case "low": return "chip-ok";
      case "medium": return "chip-warn";
      case "high": return "chip-error";
      default: return "";
    }
  }

  function readinessLabel(targetKey, readiness) {
    if (readiness === "Ready") return "可用";
    if (readiness === "Limited") {
      return ["phys:ee_pct", "phys:size_nm", "phys:pdi"].includes(targetKey) ? "探索可用 · 仅供参考" : "信号有限 · 仅供参考";
    }
    return "暂未开放预测";
  }

  function $(selector, root = document) { return root.querySelector(selector); }
  function $all(selector, root = document) { return Array.from(root.querySelectorAll(selector)); }

  // Mobile nav toggle
  const toggle = document.querySelector("[data-nav-toggle]");
  const nav = document.querySelector("[data-nav]");
  if (toggle && nav) {
    toggle.addEventListener("click", function () {
      const open = nav.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  // Copy-to-clipboard buttons
  async function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }

  document.addEventListener("click", async function (ev) {
    const btn = ev.target.closest("[data-copy-text]");
    if (!btn) return;
    const text = btn.getAttribute("data-copy-text") || "";
    const original = btn.textContent;
    const ok = await copyText(text);
    btn.textContent = ok ? "已复制" : "复制失败";
    setTimeout(function () { btn.textContent = original; }, 1600);
  });

  window.LNP = Object.assign(window.LNP || {}, {
    csrfToken,
    escapeHtml,
    apiRequest,
    fmtNumber,
    fmtCompact,
    statusClass,
    readinessLabel,
    copyText,
    $,
    $all,
  });
})();