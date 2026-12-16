"""Config-driven OEM Operation Manual ingestion and narrative extraction."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Pattern, Tuple

import pypdf

from .config import ProjectConfig

CHAPTER_BANNER_RE = re.compile(r"\bPage\s+(\d+)-(\d+)\s+of\s+\d+", re.IGNORECASE)
CTRL_HEAD_RE = re.compile(r"^(31\.\d+(?:\.\d+)*)\s+(.+)$")

STANDARD_ABBREVIATIONS: Dict[str, str] = {
    "AIND": "Analog Indication function block (alarming & sensor fault monitoring)",
    "AI": "Analog Input (4–20 mA / HART or fieldbus)",
    "AO": "Analog Output (4–20 mA)",
    "AS": "Automatic Duty/Standby Switchover block",
    "ASP": "Auto Setpoint (operator-entered setpoint)",
    "BMS": "Burner Management System / Boiler Protection System",
    "BPCS": "Basic Process Control System (DCS)",
    "CLC": "Closed-Loop Control",
    "CONDIR": "Controller Direction (0 = Direct Acting, 1 = Reverse Acting)",
    "DCS": "Distributed Control System",
    "DI": "Digital Input",
    "DO": "Digital Output",
    "DOL": "Direct-On-Line (Motor Starter)",
    "FC": "Fail Closed / Force Control Condition (FC1, FC2)",
    "FCD": "Functional Control Diagram",
    "FDS": "Functional Design Specification",
    "FL": "Fail Last / Stay-Put",
    "FO": "Fail Open",
    "FUNG": "Function Generator (piecewise-linear characterization curve)",
    "GC / SQ": "Group Control / Step Sequence",
    "HMI": "Human-Machine Interface",
    "IL_ABS": "Absolute Safety/Electrical Interlock",
    "IL_LIM": "Process Limit Interlock",
    "INTERL": "Analogue Interlock / Trip limit comparison block",
    "MANL": "Manual Loading Station block",
    "MCC": "Motor Control Centre",
    "MOT1DIR": "Single-Direction Motor control block",
    "MOT2DIR": "Two-Direction (Forward/Reverse) Motor control block",
    "MOTVAL": "Motorised On-Off / Inching Valve control block",
    "MV": "Measured Value",
    "OEM": "Original Equipment Manufacturer",
    "P&ID": "Piping and Instrumentation Diagram",
    "PID": "Proportional-Integral-Derivative Controller block",
    "PV": "Process Value",
    "REM / RSP": "Remote Mode / Remote Setpoint",
    "SEA": "Sensor Error Alarm (open loop / out-of-range fault)",
    "SGC": "Subgroup Control block",
    "SIL": "Safety Integrity Level",
    "SIS / SRS": "Safety Instrumented System / Safety Related System",
    "VSD": "Variable Speed Drive",
}


@dataclass
class ManualData:
    doc_no: str
    title: str
    revision: str
    date: str
    abbreviations: List[Tuple[str, str]] = field(default_factory=list)
    general_overview: str = ""
    design_basis: List[Tuple[str, str]] = field(default_factory=list)
    chapter_narratives: Dict[int, str] = field(default_factory=dict)
    control_loop_narratives: Dict[str, str] = field(default_factory=dict)


def _clean_manual_page_text(raw: str, skip_prefixes: List[str]) -> str:
    lines = []
    for ln in raw.splitlines():
        s = ln.strip()
        if not s:
            continue
        if any(s.startswith(p) for p in skip_prefixes):
            continue
        if re.fullmatch(r"\d{2}", s) or s in ("01",):
            continue
        lines.append(s)
    return "\n".join(lines)


def _extract_abbreviations(pages_text: List[Tuple[int, str]], extra_abbrs: Dict[str, str]) -> List[Tuple[str, str]]:
    abbrs: Dict[str, str] = {}
    in_abbr = False
    for _, txt in pages_text:
        if "ABBREVIATIONS" in txt.upper():
            in_abbr = True
        elif in_abbr and ("2 DESCRIPTION" in txt.upper() or "2.1 " in txt.upper()):
            break
        if in_abbr:
            for ln in txt.splitlines():
                m = re.match(r"^([A-Za-z0-9/\-]{2,14})\s{2,}(.+)$", ln.strip())
                if m:
                    k, v = m.group(1).strip(), m.group(2).strip()
                    if len(v) > 2 and k not in ("Page", "Rev"):
                        abbrs[k] = v

    for k, v in STANDARD_ABBREVIATIONS.items():
        abbrs.setdefault(k, v)
    for k, v in extra_abbrs.items():
        abbrs[k] = v
    return sorted(abbrs.items(), key=lambda x: x[0])


def _summarize_chapter_text(chap_num: int, raw_text: str) -> str:
    cut_markers = (
        f"{chap_num}.3 OPERATION DESCRIPTION",
        f"{chap_num}.2 OPERATION DESCRIPTION",
        "VALVE POSITION BEFORE STARTING",
        "VALVE POSITIONS BEFORE STARTING",
    )
    upper = raw_text.upper()
    cut_idx = len(raw_text)
    for cm in cut_markers:
        pos = upper.find(cm)
        if pos != -1 and pos > 300:
            cut_idx = min(cut_idx, pos)
    focused = raw_text[:cut_idx]

    paras: List[str] = []
    buf: List[str] = []
    for ln in focused.splitlines():
        s = ln.strip()
        if not s or "...." in s or re.fullmatch(r"[\d\.\-\s/]+", s):
            continue
        if re.match(rf"^{chap_num}\.\d+(?:\.\d+)*\s+[A-Z]", s) and len(s) < 90:
            if buf:
                paras.append(" ".join(buf))
                buf = []
            paras.append(f"\n**{s}**")
            continue
        buf.append(s)
        if s.endswith((".", ":", ";")) and len(" ".join(buf)) > 320:
            paras.append(" ".join(buf))
            buf = []
    if buf:
        paras.append(" ".join(buf))

    joined = "\n".join(paras).strip()
    joined = re.sub(r"\s{2,}", " ", joined)
    if len(joined) > 2800:
        trunc = joined[:2800]
        last_dot = trunc.rfind(".")
        if last_dot > 1800:
            trunc = trunc[: last_dot + 1]
        joined = trunc
    return joined


def _parse_control_loops(ch_text: str, tag_re: Pattern[str]) -> Dict[str, str]:
    narratives: Dict[str, str] = {}
    current_head = ""
    current_lines: List[str] = []

    def flush():
        if not current_head or not current_lines:
            return
        body = re.sub(r"\s+", " ", " ".join(current_lines)).strip()
        if len(body) < 30:
            return
        narratives[current_head] = body
        lead_tags = set(tag_re.findall(current_head + " " + body[:120]))
        for tg in lead_tags:
            narratives[tg] = f"[OEM Manual {current_head}] {body[:950]}"
        for tg in set(tag_re.findall(body[120:550])):
            if tg not in narratives:
                narratives[tg] = f"[OEM Manual {current_head}] {body[:950]}"

    for ln in ch_text.splitlines():
        s = ln.strip()
        if not s or "...." in s:
            continue
        m = CTRL_HEAD_RE.match(s)
        if m and len(s) < 110:
            flush()
            current_head = s
            current_lines = []
        else:
            current_lines.append(s)
    flush()
    return narratives


def ingest_manual(
    pdf_path: str,
    config: ProjectConfig,
    cache_dir: str | None = None,
) -> ManualData:
    """Parse OEM Operation Manual PDF (or return config-driven defaults if no manual PDF provided)."""
    mc = config.manual_config
    if not pdf_path or not os.path.exists(pdf_path):
        abbrs = sorted({**STANDARD_ABBREVIATIONS, **config.extra_abbreviations}.items(), key=lambda x: x[0])
        return ManualData(
            doc_no=mc.doc_no,
            title=mc.title,
            revision=mc.revision,
            date=mc.date,
            abbreviations=abbrs,
            general_overview=mc.general_overview_intro,
            design_basis=list(mc.design_basis),
        )

    cache_file = os.path.join(cache_dir, "manual_cache.json") if cache_dir else None
    if cache_file and os.path.exists(cache_file) and os.path.getmtime(cache_file) >= os.path.getmtime(pdf_path):
        try:
            with open(cache_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("cache_version") == 2:
                return ManualData(
                    doc_no=data["doc_no"],
                    title=data["title"],
                    revision=data["revision"],
                    date=data["date"],
                    abbreviations=[tuple(x) for x in data["abbreviations"]],
                    general_overview=data["general_overview"],
                    design_basis=[tuple(x) for x in data["design_basis"]],
                    chapter_narratives={int(k): v for k, v in data["chapter_narratives"].items()},
                    control_loop_narratives=data["control_loop_narratives"],
                )
        except Exception:
            pass

    tag_re = re.compile(config.tag_patterns.instrument_regex)
    reader = pypdf.PdfReader(pdf_path)
    chapters_pages: Dict[int, List[Tuple[int, str]]] = {}
    for idx, page in enumerate(reader.pages):
        raw = page.extract_text() or ""
        m = CHAPTER_BANNER_RE.search(raw)
        chap = int(m.group(1)) if m else 0
        cleaned = _clean_manual_page_text(raw, mc.boilerplate_prefixes)
        chapters_pages.setdefault(chap, []).append((idx + 1, cleaned))

    abbrs = _extract_abbreviations(chapters_pages.get(1, []), config.extra_abbreviations)

    ch2_txt = "\n".join(t for _, t in chapters_pages.get(2, []))
    ch3_txt = "\n".join(t for _, t in chapters_pages.get(3, []))
    general_parts = [
        _summarize_chapter_text(2, ch2_txt)[:1800],
        _summarize_chapter_text(3, ch3_txt)[:1800],
    ]
    general_overview = "\n\n".join(p for p in general_parts if p) or mc.general_overview_intro

    chapter_narratives: Dict[int, str] = {}
    for ch in range(4, 30):
        pages = chapters_pages.get(ch, [])
        if pages:
            chapter_narratives[ch] = _summarize_chapter_text(ch, "\n".join(t for _, t in pages))

    ch31_raw = "\n".join(t for _, t in chapters_pages.get(31, []))
    ctrl_narratives = _parse_control_loops(ch31_raw, tag_re)

    md = ManualData(
        doc_no=mc.doc_no,
        title=mc.title,
        revision=mc.revision,
        date=mc.date,
        abbreviations=abbrs,
        general_overview=general_overview,
        design_basis=list(mc.design_basis),
        chapter_narratives=chapter_narratives,
        control_loop_narratives=ctrl_narratives,
    )

    if cache_file:
        os.makedirs(os.path.dirname(cache_file), exist_ok=True)
        with open(cache_file, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "cache_version": 2,
                    "doc_no": md.doc_no,
                    "title": md.title,
                    "revision": md.revision,
                    "date": md.date,
                    "abbreviations": md.abbreviations,
                    "general_overview": md.general_overview,
                    "design_basis": md.design_basis,
                    "chapter_narratives": md.chapter_narratives,
                    "control_loop_narratives": md.control_loop_narratives,
                },
                fh,
                indent=2,
                ensure_ascii=False,
            )

    return md
