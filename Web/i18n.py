# -*- coding: utf-8 -*-
"""Lightweight server/client localization helpers for the Web UI.

Chinese remains the source language in templates and scripts.  When the English
locale is active, server-rendered HTML is translated on the way out and the
browser runtime translates dynamically injected content as well.
"""
from __future__ import annotations

import gzip
import json
import re
from pathlib import Path
from typing import Any

from i18n_dict import EXACT, PATTERNS, PHRASES

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_TAG_RE = re.compile(r"(<[^>]*>)", re.S)
_ATTR_RE = re.compile(
    r'(\b(?:placeholder|title|aria-label|alt|data-short|data-metric-label)=")([^"]*)(")',
    re.I,
)
_TAG_NAME_RE = re.compile(r"^<\s*(/?)\s*([a-zA-Z0-9:-]+)")
_SKIP_TAGS = {"script", "style"}

# Longest first so phrases are not partially replaced by shorter keys.
_EXACT_KEYS = sorted(EXACT.keys(), key=len, reverse=True)
_EXACT_RE = re.compile("|".join(re.escape(k) for k in _EXACT_KEYS)) if _EXACT_KEYS else None


def _lookup_core(core: str) -> str:
    collapsed = re.sub(r"\s+", " ", core).strip()
    if collapsed in EXACT:
        return EXACT[collapsed]
    out = collapsed
    changed = False
    for rx, repl in PATTERNS:
        new = rx.sub(repl, out)
        if new != out:
            out = new
            changed = True
    if changed and _CJK_RE.search(out):
        for zh, en in PHRASES.items():
            out = out.replace(zh, en)
    return out


_NOTE_TRANSLATIONS = None
_NOTE_BOLD_RE = re.compile(r"\*\*(?=\S)([^*\n]*?[A-Za-z0-9\u4e00-\u9fff][^*\n]*?)\*\*")
_NOTE_CODE_RE = re.compile(r"`([^`\n]+)`")


def clean_note(value: str) -> str:
    """Render note Markdown as plain text without touching significance asterisks."""
    if not value:
        return value
    value = _NOTE_BOLD_RE.sub(r"\1", value)
    value = _NOTE_CODE_RE.sub(r"\1", value)
    return value


def translate_note(value: str) -> str:
    """Translate raw extraction notes for the English UI when a cached translation exists."""
    global _NOTE_TRANSLATIONS
    if not value or not _CJK_RE.search(value):
        return value
    if _NOTE_TRANSLATIONS is None:
        path = Path(__file__).with_name("i18n_notes_en.json.gz")
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                _NOTE_TRANSLATIONS = json.load(fh)
        except Exception:
            _NOTE_TRANSLATIONS = {}
    return _NOTE_TRANSLATIONS.get(value, value)


def translate_text(value: str) -> str:
    if not value or not _CJK_RE.search(value):
        return value
    m = re.match(r"^(\s*)(.*?)(\s*)$", value, re.S)
    if not m:
        return value
    lead, core, trail = m.group(1), m.group(2), m.group(3)
    if not core or not _CJK_RE.search(core):
        return value
    out = _lookup_core(core)
    return lead + out + trail


def _translate_tag(tag: str) -> str:
    if not _CJK_RE.search(tag):
        return tag

    def repl(match: re.Match[str]) -> str:
        raw = match.group(2)
        # Preserve HTML entities while translating visible words.
        translated = translate_text(raw)
        return match.group(1) + translated + match.group(3)

    return _ATTR_RE.sub(repl, tag)


def translate_html(document: str) -> str:
    if not document or not _CJK_RE.search(document):
        return document
    parts = _TAG_RE.split(document)
    out: list[str] = []
    skip_depth = 0
    skip_tag = ""
    for part in parts:
        if part.startswith("<") and part.endswith(">"):
            m = _TAG_NAME_RE.match(part)
            tag = (m.group(2).lower() if m else "")
            closing = bool(m and m.group(1) == "/")
            self_closing = part.rstrip().endswith("/>")
            if tag in _SKIP_TAGS:
                if closing:
                    skip_depth = max(0, skip_depth - 1)
                elif not self_closing:
                    skip_depth += 1
                    skip_tag = tag
            out.append(part if skip_depth else _translate_tag(part))
        else:
            if skip_depth:
                out.append(part)
            else:
                out.append(translate_text(part))
    return "".join(out)


def js_bundle() -> str:
    patterns: list[list[Any]] = []
    for rx, repl in PATTERNS:
        flags = "g"
        py_flags = rx.flags
        if py_flags & re.IGNORECASE:
            flags += "i"
        if py_flags & re.MULTILINE:
            flags += "m"
        js_repl = re.sub(r"\\(\d+)", r"$\1", repl)
        patterns.append([rx.pattern, flags, js_repl])
    payload = {"exact": EXACT, "patterns": patterns, "phrases": PHRASES}
    return "window.LNP_I18N = " + json.dumps(payload, ensure_ascii=False) + ";\n"
