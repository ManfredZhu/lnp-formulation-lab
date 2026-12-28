/* LNP Formulation Lab — runtime English translator for static & dynamic UI. */
(function () {
  "use strict";
  if (window.LNPI18N && window.LNPI18N.ready) return;

  const IS_EN = (document.documentElement.lang || "").toLowerCase().indexOf("en") === 0;
  const DATA = window.LNP_I18N || { exact: {}, patterns: [] };
  const EXACT = DATA.exact || {};
  const CJK_RE = /[\u3400-\u4dbf\u4e00-\u9fff]/;

  function escapeRegExp(s) {
    return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  const patterns = (DATA.patterns || []).map(function (p) {
    try { return [new RegExp(p[0], p[1]), p[2]]; }
    catch (err) { return null; }
  }).filter(Boolean);

  function translateString(value) {
    if (!IS_EN || typeof value !== "string" || !CJK_RE.test(value)) return value;
    const m = value.match(/^(\s*)([\s\S]*?)(\s*)$/);
    if (!m) return value;
    const lead = m[1], raw = m[2], trail = m[3];
    if (!raw || !CJK_RE.test(raw)) return value;
    let core = raw.replace(/\s+/g, " ").trim();
    // Combined validation errors are joined with Chinese semicolons; translate
    // the structure once and each field-level segment individually.
    if (core.indexOf("评估失败：") === 0) {
      const segs = core.slice(5).split("；").map(function (x) { return x.trim(); }).filter(Boolean);
      return lead + "Evaluation failed: " + segs.map(translateString).join("; ") + trail;
    }
    let out;
    if (Object.prototype.hasOwnProperty.call(EXACT, core)) {
      out = EXACT[core];
    } else {
      out = core;
      let changed = false;
      for (let i = 0; i < patterns.length; i++) {
        const next = out.replace(patterns[i][0], patterns[i][1]);
        if (next !== out) { out = next; changed = true; }
      }
      if (changed && CJK_RE.test(out)) {
        const phrases = DATA.phrases || {};
        Object.keys(phrases).sort(function (a, b) { return b.length - a.length; }).forEach(function (zh) {
          out = out.split(zh).join(phrases[zh]);
        });
      }
    }
    return lead + out + trail;
  }

  const ATTRS = ["placeholder", "title", "aria-label", "alt", "data-metric-label", "data-short"];
  const SKIP_TAGS = { SCRIPT: 1, STYLE: 1, NOSCRIPT: 1 };
  const SKIP_ATTRS = { "data-search-chip": 1 };

  function translateAttr(el, name) {
    if (!el || el.nodeType !== 1 || SKIP_ATTRS[name] || ATTRS.indexOf(name) < 0) return;
    const raw = el.getAttribute(name);
    if (!raw || !CJK_RE.test(raw)) return;
    const tr = translateString(raw);
    if (tr !== raw) el.setAttribute(name, tr);
  }

  function translateTextNode(node) {
    if (!node || node.nodeType !== 3) return;
    const parent = node.parentNode;
    if (parent && parent.nodeType === 1 && SKIP_TAGS[parent.tagName]) return;
    const raw = node.nodeValue;
    if (!raw || !CJK_RE.test(raw)) return;
    const tr = translateString(raw);
    if (tr !== raw) node.nodeValue = tr;
  }

  function translateNode(node) {
    if (!node) return;
    if (node.nodeType === 3) { translateTextNode(node); return; }
    if (node.nodeType !== 1) return;
    if (SKIP_TAGS[node.tagName]) return;
    for (let i = 0; i < ATTRS.length; i++) translateAttr(node, ATTRS[i]);
    if (node.tagName === "TITLE") {
      translateTextNode(node.firstChild);
      return;
    }
    const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT, null);
    const texts = [];
    while (walker.nextNode()) texts.push(walker.currentNode);
    for (let i = 0; i < texts.length; i++) translateTextNode(texts[i]);
    const descendants = node.querySelectorAll ? node.querySelectorAll("[placeholder],[title],[aria-label],[alt],[data-metric-label],[data-short]") : [];
    for (let i = 0; i < descendants.length; i++) {
      const el = descendants[i];
      for (let j = 0; j < ATTRS.length; j++) translateAttr(el, ATTRS[j]);
    }
  }

  function withLang(url) {
    if (!IS_EN || typeof url !== "string") return url;
    if (!url || url.charAt(0) !== "/" || url.indexOf("//") === 0) return url;
    if (url.indexOf("/static/") === 0 || url.indexOf("/api/") === 0 || url.indexOf("/i18n.js") === 0) return url;
    const hashIdx = url.indexOf("#");
    let base = hashIdx >= 0 ? url.slice(0, hashIdx) : url;
    const hash = hashIdx >= 0 ? url.slice(hashIdx) : "";
    if (base === "/" || base === "") return base + hash;
    if (/[?&]lang=/.test(base)) return url;
    return base + (base.indexOf("?") >= 0 ? "&" : "?") + "lang=en" + hash;
  }

  function patchCanvas() {
    ["CanvasRenderingContext2D", "OffscreenCanvasRenderingContext2D"].forEach(function (name) {
      const Ctor = window[name];
      if (!Ctor || !Ctor.prototype || Ctor.prototype.__lnpI18nPatched) return;
      const proto = Ctor.prototype;
      ["fillText", "strokeText"].forEach(function (fn) {
        if (typeof proto[fn] !== "function") return;
        const orig = proto[fn];
        proto[fn] = function (text) {
          const args = Array.prototype.slice.call(arguments);
          if (typeof text === "string") args[0] = translateString(text);
          return orig.apply(this, args);
        };
      });
      if (typeof proto.measureText === "function") {
        const origMeasure = proto.measureText;
        proto.measureText = function (text) {
          return origMeasure.call(this, typeof text === "string" ? translateString(text) : text);
        };
      }
      proto.__lnpI18nPatched = true;
    });
  }

  window.LNPI18N = {
    ready: true,
    en: IS_EN,
    lang: IS_EN ? "en" : "zh",
    translateString: translateString,
    withLang: withLang,
  };

  if (!IS_EN) return;

  patchCanvas();
  if (document.title && CJK_RE.test(document.title)) document.title = translateString(document.title);
  translateNode(document.body || document.documentElement);

  if (window.MutationObserver && document.body) {
    const observer = new MutationObserver(function (mutations) {
      for (let i = 0; i < mutations.length; i++) {
        const mut = mutations[i];
        if (mut.type === "characterData") {
          translateTextNode(mut.target);
        } else if (mut.type === "attributes") {
          translateAttr(mut.target, mut.attributeName);
        } else if (mut.addedNodes && mut.addedNodes.length) {
          for (let j = 0; j < mut.addedNodes.length; j++) translateNode(mut.addedNodes[j]);
        }
      }
    });
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ATTRS,
    });
  }
})();
