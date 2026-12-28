/* Explore — multi-select comparison bar + linked sort options */
(function () {
  "use strict";
  const { $, $all } = window.LNP;
  const qInput = $(".filter-panel input[name='q']");
  $all("[data-search-chip]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (!qInput) return;
      qInput.value = btn.getAttribute("data-search-chip") || "";
      const form = qInput.closest("form");
      if (form) form.submit();
    });
  });

  /* 排序联动：效力排序随递送途径与读数类型调整 */
  const routeSel = $("[data-filter-route]");
  const targetSel = $("[data-filter-target]");
  const sortSel = $("[data-filter-sort]");
  const sortOpts = sortSel ? Array.prototype.slice.call(sortSel.querySelectorAll("option")) : [];
  const DEFAULT_SORT = "size_nm";

  function sortCompatible(opt, route, family) {
    const fam = opt.getAttribute("data-sort-family") || "";
    if (!fam) return true;
    const rt = route || "";
    const fm = family || "";
    if (rt === "none") return false;
    if (fm && fm !== fam) return false;
    const needRoute = opt.getAttribute("data-sort-route") || "";
    if (rt) {
      if (needRoute) return rt === needRoute;
      return rt !== "in_vitro";
    }
    return true;
  }

  function refreshSortOptions() {
    if (!sortSel) return;
    const route = routeSel ? routeSel.value : "";
    const family = targetSel ? targetSel.value : "";
    sortOpts.forEach(function (opt) {
      const ok = sortCompatible(opt, route, family);
      opt.disabled = !ok;
      opt.hidden = !ok;
    });
    const current = sortOpts.find(function (opt) { return opt.selected; });
    if (current && (current.disabled || current.hidden)) {
      const fallback = sortOpts.find(function (opt) { return opt.value === DEFAULT_SORT && !opt.disabled; });
      if (fallback) fallback.selected = true;
    }
    Array.prototype.slice.call(sortSel.querySelectorAll("optgroup")).forEach(function (group) {
      const any = Array.prototype.slice.call(group.querySelectorAll("option")).some(function (opt) {
        return !opt.disabled;
      });
      group.disabled = !any;
      group.hidden = !any;
    });
  }

  if (sortSel) {
    if (routeSel) routeSel.addEventListener("change", refreshSortOptions);
    if (targetSel) targetSel.addEventListener("change", refreshSortOptions);
    refreshSortOptions();
  }

  const bar = $("[data-compare-bar]");
  if (!bar) return;
  const checks = $all(".compare-check");
  const countEl = $("[data-compare-count]", bar);
  const summary = $("[data-compare-summary]", bar);
  const chipsEl = $("[data-compare-chips]", bar);
  const goBtn = $("[data-compare-go]", bar);
  const clearBtn = $("[data-compare-clear]", bar);
  const MAX = 3;
  const STORAGE_KEY = "lnp_explore_compare_selection_v1";

  function readStored() {
    try {
      const raw = window.sessionStorage.getItem(STORAGE_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      if (!Array.isArray(arr)) return [];
      const seen = {};
      const out = [];
      arr.forEach(function (item) {
        if (!item || typeof item.id !== "string" || !item.id || seen[item.id]) return;
        seen[item.id] = true;
        out.push({ id: item.id, label: typeof item.label === "string" && item.label ? item.label : item.id });
      });
      return out.slice(0, MAX);
    } catch (err) {
      return [];
    }
  }

  function writeStored() {
    try {
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(selection));
    } catch (err) {
      /* storage can be unavailable in private mode; URL params still work per navigation */
    }
  }

  function paramIds() {
    try {
      return new URLSearchParams(window.location.search).getAll("compare_ids").filter(Boolean);
    } catch (err) {
      return [];
    }
  }

  function initSelection() {
    const stored = readStored();
    const byId = {};
    stored.forEach(function (item) { byId[item.id] = item; });
    checks.forEach(function (c) {
      if (!byId[c.value]) {
        byId[c.value] = { id: c.value, label: c.getAttribute("data-compare-label") || c.value };
      }
    });
    const incoming = paramIds();
    if (incoming.length) {
      const seen = {};
      selection = [];
      incoming.forEach(function (id) {
        if (seen[id]) return;
        seen[id] = true;
        selection.push(byId[id] || { id: id, label: id });
      });
      selection = selection.slice(0, MAX);
      writeStored();
      try {
        const url = new URL(window.location.href);
        url.searchParams.delete("compare_ids");
        window.history.replaceState(null, "", url.pathname + (url.search || "") + url.hash);
      } catch (err) {
        /* ignore history restrictions */
      }
    } else {
      selection = stored;
    }
  }

  let selection = [];
  initSelection();

  function renderChips() {
    if (!chipsEl) return;
    chipsEl.textContent = "";
    selection.forEach(function (item) {
      const chip = document.createElement("span");
      chip.className = "compare-chip";
      const name = document.createElement("span");
      name.className = "compare-chip-name";
      name.textContent = item.label;
      name.title = item.label;
      chip.appendChild(name);
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "compare-chip-remove";
      remove.setAttribute("aria-label", "移除已选配方");
      remove.title = "移除已选配方";
      remove.textContent = "×";
      remove.addEventListener("click", function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        selection = selection.filter(function (x) { return x.id !== item.id; });
        writeStored();
        refresh();
      });
      chip.appendChild(remove);
      chipsEl.appendChild(chip);
    });
  }

  function refresh(flash) {
    const ids = selection.map(function (item) { return item.id; });
    countEl.textContent = String(ids.length);
    bar.hidden = ids.length === 0 && !flash;
    if (goBtn) goBtn.disabled = ids.length === 0;
    checks.forEach(function (c) {
      c.checked = ids.indexOf(c.value) >= 0;
      c.disabled = !c.checked && ids.length >= MAX;
    });
    renderChips();
    if (flash) {
      const original = " / 3 个配方已选择";
      summary.lastChild.textContent = "，最多选择 3 个。" + flash;
      setTimeout(function () { summary.lastChild.textContent = original; }, 2200);
    }
  }

  checks.forEach(function (c) {
    c.addEventListener("change", function () {
      if (c.checked) {
        if (selection.length >= MAX && !selection.some(function (x) { return x.id === c.value; })) {
          c.checked = false;
          refresh("请先取消一个已选配方");
          return;
        }
        if (!selection.some(function (x) { return x.id === c.value; })) {
          selection.push({ id: c.value, label: c.getAttribute("data-compare-label") || c.value });
        }
      } else {
        selection = selection.filter(function (x) { return x.id !== c.value; });
      }
      writeStored();
      refresh();
    });
  });

  if (clearBtn) {
    clearBtn.addEventListener("click", function () {
      selection = [];
      writeStored();
      refresh();
    });
  }

  if (goBtn) {
    goBtn.addEventListener("click", function () {
      const ids = selection.map(function (item) { return item.id; });
      if (!ids.length) return;
      writeStored();
      const params = new URLSearchParams();
      ids.forEach(function (id) { params.append("ids", id); });
      try {
        const backUrl = new URL(window.location.href);
        backUrl.searchParams.delete("compare_ids");
        backUrl.hash = "";
        params.set("back", backUrl.pathname + (backUrl.search || ""));
      } catch (err) {
        /* omit back if URL construction is unavailable */
      }
      let target = "/explore/compare?" + params.toString();
      if (window.LNPI18N && window.LNPI18N.withLang) target = window.LNPI18N.withLang(target);
      window.location.href = target;
    });
  }

  refresh();
})();
document.addEventListener("change", function (e) {
  var sel = e.target.closest ? e.target.closest("select[data-page-size]") : null;
  if (sel && sel.value) window.location.href = sel.value;
});
