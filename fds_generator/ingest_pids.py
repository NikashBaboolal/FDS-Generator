"""Config-driven P&ID ingestion and tag cross-reference indexer."""

from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from typing import Dict, List, Pattern, Tuple

import pypdf

from .config import ProjectConfig
from .models import PIDSheet

DATE_RE = re.compile(r"\b(\d{2}[./-]\d{2}[./-]\d{4})\b")
REV_RE = re.compile(r"\bRev(?:ision)?\.?\s*([A-Za-z0-9]+)\b", re.IGNORECASE)


def _extract_title_from_pid_text(
    text: str,
    page_num: int,
    doc_no_re: Pattern[str],
    inst_re: Pattern[str],
    equip_re: Pattern[str],
    skip_words: List[str],
) -> Tuple[str, str, str, str]:
    doc_match = doc_no_re.search(text)
    doc_no = doc_match.group(1) if doc_match else f"PID-SH-{page_num:03d}"

    date_match = DATE_RE.search(text)
    date_str = date_match.group(1) if date_match else ""

    rev_match = REV_RE.search(text)
    rev_str = f"Rev {rev_match.group(1)}" if rev_match else "Rev 0"

    skip_set = {w.upper() for w in skip_words}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    candidates = []
    for ln in lines:
        up = ln.upper()
        if doc_no in ln or (date_str and date_str in ln):
            continue
        if len(ln) < 5 or len(ln) > 90:
            continue
        if any(sw == up or up.startswith(sw + " ") for sw in skip_set):
            continue
        if re.fullmatch(r"[\d\W]+", ln):
            continue
        if inst_re.fullmatch(ln) or equip_re.fullmatch(ln):
            continue
        if any(
            kw in up
            for kw in (
                "SYSTEM", "BOILER", "WATER", "STEAM", "DRUM", "SUPERHEATER",
                "ECONOMISER", "ECONOMIZER", "AIR", "FLUE", "ASH", "BUNKER",
                "BURNER", "SAND", "FUEL", "FILTER", "DOSING", "SAMPLING",
                "LEGEND", "SYMBOL", "FURNACE", "CONDENSATE", "FEEDWATER",
                "BLOWDOWN", "CHEMICAL", "COMBUSTION", "TURBINE", "COOLING",
                "PROCESS", "TANK", "REACTOR", "EVAPORATOR",
            )
        ):
            candidates.append(ln)

    title = candidates[-1] if candidates else f"P&ID Sheet {page_num}"
    title = re.sub(r"\s+", " ", title).strip(" -:")
    return doc_no, title, rev_str, date_str


def _extract_valve_hints(text: str, inst_re: Pattern[str]) -> Dict[str, str]:
    hints: Dict[str, str] = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for idx, ln in enumerate(lines):
        tags = inst_re.findall(ln)
        if not tags:
            continue
        window = " ".join(lines[max(0, idx - 2) : min(len(lines), idx + 3)]).upper()
        for tg in tags:
            parts = tg.split("-")
            if len(parts) < 3:
                continue
            fn = parts[1]
            if not any(ch in fn for ch in ("V", "Y")):
                continue
            hint_parts = []
            if re.search(r"\bFC\b|FAIL\s*CLOSE", window):
                hint_parts.append("FC (Fail Closed)")
            elif re.search(r"\bFO\b|FAIL\s*OPEN", window):
                hint_parts.append("FO (Fail Open)")
            elif re.search(r"\bFL\b|FAIL\s*LAST|STAY\s*PUT", window):
                hint_parts.append("FL (Fail Last / Stay-Put)")
            if re.search(r"\bM\b|MOTOR", window):
                hint_parts.append("Motorized")
            if hint_parts:
                hints[tg] = ", ".join(hint_parts)
    return hints


def ingest_pids(
    pdf_path: str,
    config: ProjectConfig,
    cache_dir: str | None = None,
) -> Tuple[List[PIDSheet], Dict[str, List[PIDSheet]], Dict[str, str]]:
    """Parse P&ID binder PDF using configured tag regexes."""
    if not pdf_path or not os.path.exists(pdf_path):
        return [], {}, {}

    inst_re = re.compile(config.tag_patterns.instrument_regex)
    equip_re = re.compile(config.tag_patterns.equipment_regex)
    doc_no_re = re.compile(config.tag_patterns.pid_doc_no_regex)

    cache_file = os.path.join(cache_dir, "pid_cache.json") if cache_dir else None
    sheets: List[PIDSheet] | None = None
    if cache_file and os.path.exists(cache_file) and os.path.getmtime(cache_file) >= os.path.getmtime(pdf_path):
        try:
            with open(cache_file, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if raw.get("cache_version") == 2 and "sheets" in raw:
                sheets = [PIDSheet(**item) for item in raw["sheets"]]
        except Exception:
            sheets = None

    if sheets is None:
        reader = pypdf.PdfReader(pdf_path)
        sheets = []
        for idx, page in enumerate(reader.pages):
            txt = page.extract_text() or ""
            doc_no, title, rev, date_str = _extract_title_from_pid_text(
                txt, idx + 1, doc_no_re, inst_re, equip_re, config.pid_skip_words
            )
            inst_tags = sorted(set(inst_re.findall(txt)))
            equip_raw = set(equip_re.findall(txt))
            equip_tags = sorted(t for t in equip_raw if t not in doc_no)
            vhints = _extract_valve_hints(txt, inst_re)
            sheets.append(
                PIDSheet(
                    page_num=idx + 1,
                    doc_no=doc_no,
                    title=title,
                    revision=rev,
                    date=date_str,
                    tags=inst_tags,
                    equip_tags=equip_tags,
                    valve_hints=vhints,
                )
            )
        if cache_file:
            os.makedirs(os.path.dirname(cache_file), exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as fh:
                json.dump({"cache_version": 2, "sheets": [s.__dict__ for s in sheets]}, fh, indent=2, ensure_ascii=False)

    tag_index: Dict[str, List[PIDSheet]] = defaultdict(list)
    all_valve_hints: Dict[str, str] = {}
    for sh in sheets:
        for tg in sh.tags:
            tag_index[tg].append(sh)
        for eq in sh.equip_tags:
            tag_index[eq].append(sh)
        all_valve_hints.update(sh.valve_hints)

    return sheets, dict(tag_index), all_valve_hints
