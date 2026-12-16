"""Config-driven coordinate-aware parser and multi-sheet consolidator for vector FCD/FUP diagrams."""

from __future__ import annotations

import concurrent.futures
import glob
import json
import os
import re
from collections import defaultdict
from dataclasses import asdict
from typing import Dict, List, Optional, Pattern, Tuple

import pypdf

from .config import ParserCoordsConfig, ProjectConfig
from .models import (
    ConsolidatedLoop,
    FCDSheetRaw,
    KNOWN_FUNCTION_BLOCKS,
    LoopArchetype,
    RailSignal,
)

XREF_FULL_TEMPLATE = r"(\d+)/(\d+)\s+({tag_pat})\s+Draw\.\s*no:\s*(\d+)"
XREF_SHORT_RE = re.compile(r"(\d+)/(\d+)\s+Draw\.\s*no:\s*(\d+)")
RANGE_RE = re.compile(r"-?\d+(?:[.,]\d+)?\s*\.{2,3}\s*-?\d+(?:[.,]\d+)?(?:\s*[A-Za-z°%³/0-9\-]+)?")
STEP_RE = re.compile(r"\bSTEP\s*\d+\b|\bStep\s*\d+\b")

PIN_NAMES = {
    "MVHH", "MVH", "MVL", "MVLL", "AHYS",
    "DELAY_HH", "DELAY_H", "DELAY_L", "DELAY_LL",
    "FILTER", "FIL",
    "IL_HH", "IL_H", "IL_L", "IL_LL", "IL_HYST", "IL_HYS",
    "RL_HH", "RL_H", "RL_L", "RL_LL",
    "SPH", "SPL", "SP RAMP", "OUTH", "OUTL", "Y RAMP",
    "FC_IN1", "FC_IN2", "FC_IN", "CONDIR",
    "DEV", "DEVH", "DEVL", "DHYS",
    "KP", "TI", "TD", "Ti", "Td", "Kp",
    "WAIT", "SUPV", "ALARM_T", "DELAY",
}


def _cluster_rail_tokens(
    tokens: List[Tuple[float, float, float, str]],
    coords: ParserCoordsConfig,
    tag_re: Pattern[str],
    xref_re: Pattern[str],
) -> List[RailSignal]:
    if not tokens:
        return []
    lines_map: Dict[int, List[Tuple[float, float, str]]] = defaultdict(list)
    for x, y, _, txt in sorted(tokens, key=lambda t: (t[1], t[0])):
        bkey = round(y / 2.5)
        matched = None
        for k in lines_map:
            if abs(k * 2.5 - y) <= 2.5:
                matched = k
                break
        lines_map[matched if matched is not None else bkey].append((x, y, txt))

    row_lines: List[Tuple[float, str, str]] = []
    for k in sorted(lines_map.keys()):
        toks = sorted(lines_map[k], key=lambda z: z[0])
        y_avg = sum(t[1] for t in toks) / len(toks)
        main_toks = [
            t[2] for t in toks
            if not ((coords.left_io_x_min <= t[0] < coords.left_rail_x_max) or (t[0] >= coords.right_io_x_min))
        ]
        io_toks = [
            t[2] for t in toks
            if (coords.left_io_x_min <= t[0] < coords.left_rail_x_max) or (t[0] >= coords.right_io_x_min)
        ]
        ln_txt = " ".join(main_toks).strip()
        io_txt = " ".join(io_toks).strip()
        if not ln_txt and not io_txt:
            continue
        if re.fullmatch(r"[/\-\.\s]+", ln_txt) and not io_txt:
            continue
        row_lines.append((y_avg, ln_txt, io_txt))

    if not row_lines:
        return []

    groups: List[List[Tuple[float, str, str]]] = []
    cur: List[Tuple[float, str, str]] = []
    cur_has_tag = False
    cur_ended_xref = False

    for item in row_lines:
        y_val, ln_txt, io_txt = item
        is_xref = "Draw. no:" in ln_txt
        starts_new_tag = bool(tag_re.match(ln_txt)) and not is_xref

        if cur and (
            (y_val - cur[-1][0] > 10.5)
            or cur_ended_xref
            or (starts_new_tag and cur_has_tag)
        ):
            groups.append(cur)
            cur = []
            cur_has_tag = False
            cur_ended_xref = False

        cur.append(item)
        if starts_new_tag:
            cur_has_tag = True
        if is_xref:
            cur_ended_xref = True

    if cur:
        groups.append(cur)

    signals: List[RailSignal] = []
    for grp in groups:
        y_top = grp[0][0]
        grid_row = max(1, min(26, round((y_top - coords.grid_row1_y) / coords.grid_row_step) + 1))
        ordered_lines = [g[1] for g in grp if g[1]]
        io_parts = [g[2] for g in grp if g[2]]

        tag = ""
        signal_label = ""
        mnemonic = ""
        ref_page = ""
        ref_row = ""
        ref_tag = ""
        ref_draw = ""

        for ln in ordered_lines:
            xm = xref_re.search(ln)
            if xm:
                ref_page, ref_row, ref_tag, ref_draw = xm.groups()
                continue
            xm2 = XREF_SHORT_RE.search(ln)
            if xm2 and not ref_draw:
                ref_page, ref_row, ref_draw = xm2.groups()
                continue
            tm = tag_re.search(ln)
            if tm and not tag:
                tag = tm.group(0)
                rem = ln[tm.end() :].strip()
                if rem:
                    signal_label = rem
            elif not mnemonic and ln.strip() not in ("/", "-"):
                mnemonic = ln.strip()

        signals.append(
            RailSignal(
                grid_row=grid_row,
                y=round(y_top, 1),
                tag=tag,
                signal_label=signal_label,
                mnemonic=mnemonic,
                io_channel=" ".join(io_parts).strip(),
                ref_page=ref_page,
                ref_row=ref_row,
                ref_tag=ref_tag,
                ref_draw_no=ref_draw,
                raw_lines=ordered_lines,
            )
        )
    return signals


def _clean_hmi_ranges(raw_ranges: List[str]) -> List[str]:
    """Normalize HMI range strings and drop empty/stub placeholders like '..%' or '0.00... t/h'."""
    cleaned: List[str] = []
    for r in raw_ranges:
        s = re.sub(r"\s+", " ", r).strip()
        if not s:
            continue
        # Drop pure unit stubs without numeric bounds (e.g. '..%', '..t/h', '... %')
        if re.fullmatch(r"\.{2,3}\s*[A-Za-z°%³/0-9\-]*", s) and not re.search(r"\d", s):
            continue
        # Drop open-ended stubs like '0.00... t/h' where upper bound is missing
        if re.fullmatch(r"-?\d+(?:[.,]\d+)?\s*\.{2,3}\s*[A-Za-z°%³/]+", s):
            continue
        # Normalize leading-dot partial bounds like '..84bar' -> '0...84 bar'
        m_partial = re.fullmatch(r"\.{2,3}\s*(-?\d+(?:[.,]\d+)?)\s*([A-Za-z°%³/0-9\-]*)", s)
        if m_partial:
            val, unit = m_partial.groups()
            s = f"0...{val} {unit}".strip()
        # Normalize '84bar' -> '84 bar' when unit runs into number
        s = re.sub(r"(\d)(bar|mbar|kPa|MPa|°C|mm|t/h|m3/h|kg/s)\b", r"\1 \2", s)
        if s not in cleaned:
            cleaned.append(s)
    return cleaned


def _is_diagram_page(items: List[Tuple[float, float, float, str]]) -> bool:
    for _, y, _, t in items:
        if t == "Functional diagram" and 60 <= y <= 85:
            return True
    has_unit = any(t == "Unit:" and y >= 755 for _, y, _, t in items)
    has_grid = any(t in ("10", "15", "20") and x >= 1095 for x, _, _, t in items)
    return has_unit and has_grid


def _parse_single_fcd_page(
    fcd_id: str,
    filename: str,
    pdf_page_num: int,
    total_pages: int,
    items: List[Tuple[float, float, float, str]],
    config: ProjectConfig,
    tag_re: Pattern[str],
    xref_re: Pattern[str],
) -> FCDSheetRaw:
    coords = config.parser_coords
    pos_items = [(x, y, fs, t) for (x, y, fs, t) in items if not (x == 0.0 and y == 0.0)]
    zero_items = [t for (x, y, _, t) in items if x == 0.0 and y == 0.0]

    unit_tokens = [
        (x, y, t)
        for x, y, _, t in pos_items
        if 760 <= y <= 782 and 775 <= x <= 958 and t not in ("Unit:", "Order:")
    ]
    unit_tag = " ".join(t for _, _, t in sorted(unit_tokens)).strip()
    if not unit_tag:
        for _, y, _, t in pos_items:
            if y >= coords.title_y_min and tag_re.match(t):
                unit_tag = t
                break
    unit_tag = unit_tag or f"{fcd_id}_SH{pdf_page_num}"

    draw_tokens = [t for x, y, _, t in pos_items if 760 <= y <= 782 and x >= 1005 and t != "Draw. no.:"]
    draw_no = draw_tokens[0] if draw_tokens else ""

    page_tokens = [t for x, y, _, t in pos_items if 748 <= y < 762 and x >= 1005 and t != "Page:"]
    page_str = page_tokens[0] if page_tokens else f"{pdf_page_num} / {total_pages}"

    var_tokens = [
        t for x, y, _, t in sorted(pos_items, key=lambda z: (z[1], z[0]))
        if 739 <= y <= 758 and 775 <= x <= 958
    ]
    variable_type = " ".join(var_tokens).strip()

    func_tokens = [
        t for x, y, _, t in sorted(pos_items, key=lambda z: z[0])
        if 733 <= y <= 755 and 958 <= x < 1048 and t != "Function"
    ]
    function_code = " ".join(func_tokens).strip()

    is_srs = (fcd_id in config.srs_fcd_ids) or any(
        x >= 1045 and 730 <= y <= 758 and "SRS" in t.upper() for x, y, _, t in pos_items
    )

    desc_tokens = [
        (x, y, t)
        for x, y, _, t in pos_items
        if coords.title_y_min <= y < 739 and 775 <= x <= 958
    ]
    description = " ".join(t for _, _, t in sorted(desc_tokens, key=lambda z: (z[1], z[0]))).strip()

    rev_date = ""
    for x, y, _, t in pos_items:
        if 725 <= y <= 740 and 350 <= x <= 450 and re.match(r"\d{2}\.\d{2}\.\d{4}", t):
            rev_date = t
            break

    hmi_tokens = [(x, y, t) for x, y, _, t in pos_items if coords.hmi_y_min <= y < coords.hmi_y_max]
    hmi_ranges: List[str] = []
    hmi_alarms: List[str] = []
    hmi_vars: List[str] = []
    for _, _, t in sorted(hmi_tokens, key=lambda z: (z[1], z[0])):
        if ".." in t or RANGE_RE.search(t):
            if t not in ("... %",) and t not in hmi_ranges:
                hmi_ranges.append(t)
        elif "ALARM" in t.upper() or t in ("WH", "WL", "AH", "AL", "AHH", "ALL"):
            if t not in hmi_alarms:
                hmi_alarms.append(t)
        elif t in ("PV", "SP", "SPA", "OUT", "AUTO", "MAN", "REM", "AUTO SP"):
            if t not in hmi_vars:
                hmi_vars.append(t)

    left_tokens = [
        (x, y, fs, t)
        for x, y, fs, t in pos_items
        if coords.left_rail_x_min <= x < coords.left_rail_x_max and coords.rail_y_min <= y < coords.rail_y_max
    ]
    right_tokens = [
        (x, y, fs, t)
        for x, y, fs, t in pos_items
        if coords.right_rail_x_min <= x < coords.right_rail_x_max and coords.rail_y_min <= y < coords.rail_y_max
    ]
    inputs = _cluster_rail_tokens(left_tokens, coords, tag_re, xref_re)
    outputs = _cluster_rail_tokens(right_tokens, coords, tag_re, xref_re)

    center_tokens = [
        (x, y, fs, t)
        for x, y, fs, t in pos_items
        if coords.left_rail_x_max <= x < coords.right_rail_x_min and coords.rail_y_min <= y < coords.rail_y_max
    ]
    function_blocks: List[str] = []
    seen_fb = set()
    for _, _, fs, t in sorted(center_tokens, key=lambda z: (z[1], z[0])):
        tu = t.upper().strip()
        if tu in KNOWN_FUNCTION_BLOCKS and tu not in seen_fb:
            seen_fb.add(tu)
            function_blocks.append(tu)
        elif fs >= 10.5 and re.fullmatch(r"[A-Z][A-Z0-9_]{1,10}", tu) and tu not in seen_fb:
            if tu not in ("SRS", "ALARM", "AND", "OR", "NOT"):
                seen_fb.add(tu)
                function_blocks.append(tu)

    pin_values: Dict[str, str] = {}
    for px, py, pfs, pt in center_tokens:
        pin_key = pt.strip()
        if pin_key not in PIN_NAMES or pfs > 9.5:
            continue
        left_vals = [
            (vx, vt)
            for vx, vy, _, vt in center_tokens
            if px - 105 <= vx < px - 1 and abs(vy - py) <= 4.5 and vt != pin_key
        ]
        if left_vals:
            left_vals.sort(key=lambda z: z[0])
            val_str = " ".join(vt for _, vt in left_vals).strip()
            if (
                val_str
                and not all(w in PIN_NAMES for w in val_str.split())
                and val_str not in ("-", "/", "O", "MN", "MN O", "E1", "E2", "E3", "IN0", "IN1 O", "OUT")
                and re.search(r"\d", val_str)
            ):
                if pin_key not in pin_values:
                    pin_values[pin_key] = val_str

    fung_points: List[Tuple[str, str]] = []
    for zt in zero_items:
        pm = re.fullmatch(r"(-?\d+(?:[.,]\d+)?)\s+(-?\d+(?:[.,]\d+)?)", zt.strip())
        if pm:
            fung_points.append((pm.group(1), pm.group(2)))
    fung_curves = [fung_points] if fung_points else []

    calc_notes: List[str] = []
    logic_notes: List[str] = []
    step_labels: List[str] = []
    for _, _, _, t in sorted(center_tokens, key=lambda z: (z[1], z[0])):
        if any(sym in t for sym in ("=", "*", "/", "+")) and len(t) > 3:
            if t not in calc_notes and not t.startswith("Draw"):
                calc_notes.append(t)
        if STEP_RE.search(t):
            step_labels.append(t)
        if t in ("&", ">=1", ">= 1", "RS", "SR", "TON", "TOF", "1", "NOT"):
            logic_notes.append(t)
    for _, _, _, t in pos_items:
        if ("y=" in t or "SQRT" in t or "CALC" in t) and len(t) > 4 and t not in calc_notes:
            if not t.startswith("CAE:"):
                calc_notes.append(t)

    sheet_tags = set()
    for sig in inputs + outputs:
        if sig.tag:
            sheet_tags.add(sig.tag)
        if sig.ref_tag:
            sheet_tags.add(sig.ref_tag)
    for _, _, _, t in items:
        for tg in tag_re.findall(t):
            sheet_tags.add(tg)

    return FCDSheetRaw(
        fcd_id=fcd_id,
        filename=filename,
        pdf_page=pdf_page_num,
        draw_no=draw_no,
        page_str=page_str,
        unit_tag=unit_tag,
        variable_type=variable_type,
        function_code=function_code,
        description=description,
        is_srs=is_srs,
        rev_date=rev_date,
        hmi_ranges=_clean_hmi_ranges(hmi_ranges),
        hmi_alarms=hmi_alarms,
        hmi_vars=hmi_vars,
        function_blocks=function_blocks,
        pin_values=pin_values,
        fung_curves=fung_curves,
        calc_notes=calc_notes,
        logic_notes=logic_notes,
        inputs=inputs,
        outputs=outputs,
        step_labels=step_labels,
        all_tags=sorted(sheet_tags),
    )


def classify_archetype(sheets: List[FCDSheetRaw]) -> LoopArchetype:
    all_fbs = set()
    all_io = set()
    all_desc = " ".join(s.description.upper() for s in sheets)
    unit_tag = sheets[0].unit_tag.upper()
    func_code = " ".join(s.function_code.upper() for s in sheets)
    var_type = " ".join(s.variable_type.upper() for s in sheets)

    for s in sheets:
        all_fbs.update(s.function_blocks)
        for sig in s.inputs + s.outputs:
            if sig.io_channel:
                all_io.add(sig.io_channel.upper())

    has_vsd = any("VSD" in io for io in all_io) or "SPEED" in all_desc or "SPEED" in var_type

    if "MOT1DIR" in all_fbs or "MOT2DIR" in all_fbs or "MOTOR" in var_type:
        if has_vsd or ("MANL" in all_fbs and "0...100%" in " ".join(s.hmi_ranges[0] if s.hmi_ranges else "" for s in sheets)):
            return LoopArchetype.VSD_MOTOR
        return LoopArchetype.DOL_MOTOR

    if "PID" in all_fbs or "PID" in func_code or "CONTROLLER" in var_type:
        return LoopArchetype.CONTROL_LOOP

    if "VALVE" in all_fbs or "MOTVAL" in all_fbs:
        return LoopArchetype.ON_OFF_VALVE

    if "MANL" in all_fbs:
        return LoopArchetype.HAND_CONTROL

    if (
        any(fb in all_fbs for fb in ("SGC", "GC", "AS", "STEP"))
        or "-SGC-" in unit_tag
        or "-SQ-" in unit_tag
        or func_code.strip() in ("SGC", "SQ", "GC", "AS")
        or "SEQUENCE" in var_type
    ):
        return LoopArchetype.SEQUENCE_GROUP

    if (
        any(fb in all_fbs for fb in ("CALC", "AVG2", "AVG3", "AVG5", "SQRT"))
        or ("SIGNAL CONDITIONING" in var_type and "AIND" not in all_fbs)
        or re.search(r"-(EY|FY|PY|TY|LY|UY|QIY|TIY|FIY|PIY|LIY)\d*-", unit_tag)
    ):
        return LoopArchetype.CALCULATION

    if (
        "AIND" in all_fbs
        or any(fb in all_fbs for fb in ("LIZLY", "PIZLY", "TIZLY", "FIZLY", "QIZLY"))
        or re.search(r"-(TT|PT|FT|LT|AT|QT|PDT|LZT|TZT|PZT|FZT|WT|IT|ST|ZT|DT)\d*-", unit_tag)
    ):
        return LoopArchetype.TRANSMITTER

    has_di = any("DI" in io for io in all_io)
    if re.search(r"-(LS|PS|TS|FS|ZS|XS|HS|GS|SS|PDS|LZS|PZS|TZS|BS)\d*-", unit_tag) or (
        has_di and "INTERL" not in all_fbs and len(sheets[0].inputs) <= 2
    ):
        return LoopArchetype.SWITCH

    return LoopArchetype.STATUS


def ingest_single_fcd(pdf_path: str, config: ProjectConfig) -> Tuple[str, int, int, List[ConsolidatedLoop]]:
    fname = os.path.basename(pdf_path)
    fcd_id_re = re.compile(config.tag_patterns.fcd_id_regex)
    m = fcd_id_re.match(fname)
    fcd_id = m.group(1) if m else os.path.splitext(fname)[0]
    sub_cfg = config.subsystems.get(fcd_id)
    subsystem_title = sub_cfg.title if sub_cfg else fname

    tag_pat = config.tag_patterns.instrument_regex.lstrip(r"\b").rstrip(r"\b")
    tag_re = re.compile(config.tag_patterns.instrument_regex)
    xref_re = re.compile(XREF_FULL_TEMPLATE.format(tag_pat=tag_pat))

    reader = pypdf.PdfReader(pdf_path)
    total_pages = len(reader.pages)
    raw_sheets: List[FCDSheetRaw] = []

    for idx, page in enumerate(reader.pages):
        items: List[Tuple[float, float, float, str]] = []
        page.extract_text(
            visitor_text=lambda txt, cm, tm, fd, fs: items.append(
                (round(tm[4], 1), round(tm[5], 1), round(fs, 1), txt.strip())
            )
            if txt and txt.strip()
            else None
        )
        if _is_diagram_page(items):
            raw_sheets.append(
                _parse_single_fcd_page(fcd_id, fname, idx + 1, total_pages, items, config, tag_re, xref_re)
            )

    grouped: Dict[str, List[FCDSheetRaw]] = {}
    for sh in raw_sheets:
        grouped.setdefault(sh.unit_tag.strip(), []).append(sh)

    consolidated: List[ConsolidatedLoop] = []
    for unit_tag, sheets in grouped.items():
        descs = [s.description for s in sheets if s.description]
        best_desc = descs[0] if descs else unit_tag
        draw_no = next((s.draw_no for s in sheets if s.draw_no), fcd_id)
        var_type = next((s.variable_type for s in sheets if s.variable_type), "")
        func_code = next((s.function_code for s in sheets if s.function_code), "")
        is_srs = any(s.is_srs for s in sheets) or (fcd_id in config.srs_fcd_ids)
        archetype = classify_archetype(sheets)

        consolidated.append(
            ConsolidatedLoop(
                fcd_id=fcd_id,
                subsystem_title=subsystem_title,
                draw_no=draw_no,
                unit_tag=unit_tag,
                description=best_desc,
                variable_type=var_type,
                function_code=func_code,
                is_srs=is_srs,
                archetype=archetype,
                sheet_numbers=[s.pdf_page for s in sheets],
                total_fcd_pages=total_pages,
                raw_sheets=sheets,
            )
        )

    return fcd_id, total_pages, len(raw_sheets), consolidated


def _loop_from_dict(d: dict) -> ConsolidatedLoop:
    raw_sheets = []
    for sd in d.get("raw_sheets", []):
        sd_copy = dict(sd)
        sd_copy["inputs"] = [RailSignal(**x) for x in sd.get("inputs", [])]
        sd_copy["outputs"] = [RailSignal(**x) for x in sd.get("outputs", [])]
        sd_copy["fung_curves"] = [ [tuple(pt) for pt in curve] for curve in sd.get("fung_curves", []) ]
        raw_sheets.append(FCDSheetRaw(**sd_copy))
    d_copy = dict(d)
    d_copy["archetype"] = LoopArchetype(d["archetype"])
    d_copy["raw_sheets"] = raw_sheets
    return ConsolidatedLoop(**d_copy)


def _ingest_fcd_worker(args: Tuple[str, ProjectConfig, Optional[str]]) -> Optional[dict]:
    fpath, config, cache_dir = args
    base = os.path.basename(fpath)
    fcd_id_re = re.compile(config.tag_patterns.fcd_id_regex)
    m = fcd_id_re.match(base)
    fcd_id_guess = m.group(1) if m else os.path.splitext(base)[0]

    cache_file = os.path.join(cache_dir, "fcds", f"{fcd_id_guess}.json") if cache_dir else None
    if cache_file and os.path.exists(cache_file) and os.path.getmtime(cache_file) >= os.path.getmtime(fpath):
        try:
            with open(cache_file, "r", encoding="utf-8") as fh:
                cached = json.load(fh)
            if cached.get("cache_version") == 2:
                loops = [_loop_from_dict(lp) for lp in cached["loops"]]
                return {
                    "fcd_id": cached["fcd_id"],
                    "filename": cached["filename"],
                    "total_pages": cached["total_pages"],
                    "diagram_pages": cached["diagram_pages"],
                    "loops": loops,
                }
        except Exception:
            pass

    fcd_id, total_pages, diag_pages, loops = ingest_single_fcd(fpath, config)
    if diag_pages == 0 and not loops:
        return None

    if cache_file:
        os.makedirs(os.path.dirname(cache_file), exist_ok=True)
        serializable_loops = []
        for lp in loops:
            ld = asdict(lp)
            ld["archetype"] = lp.archetype.value
            serializable_loops.append(ld)
        with open(cache_file, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "cache_version": 2,
                    "fcd_id": fcd_id,
                    "filename": base,
                    "total_pages": total_pages,
                    "diagram_pages": diag_pages,
                    "loops": serializable_loops,
                },
                fh,
                ensure_ascii=False,
            )

    return {
        "fcd_id": fcd_id,
        "filename": base,
        "total_pages": total_pages,
        "diagram_pages": diag_pages,
        "loops": loops,
    }


def ingest_all_fcds(
    logic_dir: str,
    config: ProjectConfig,
    only_fcd: Optional[str] = None,
    cache_dir: Optional[str] = None,
    max_workers: Optional[int] = None,
) -> Dict[str, dict]:
    if not logic_dir or not os.path.exists(logic_dir):
        return {}
    pattern = os.path.join(logic_dir, config.tag_patterns.fcd_file_glob)
    files = [
        fpath
        for fpath in sorted(glob.glob(pattern))
        if "Function Block Description" not in os.path.basename(fpath)
        and (not only_fcd or only_fcd in os.path.basename(fpath))
    ]
    if not files:
        return {}

    workers = max_workers if max_workers is not None else min(os.cpu_count() or 4, 8, len(files))
    tasks = [(fpath, config, cache_dir) for fpath in files]

    results: Dict[str, dict] = {}
    if workers > 1 and len(tasks) > 1:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            for item in ex.map(_ingest_fcd_worker, tasks):
                if item is not None:
                    results[item["fcd_id"]] = item
    else:
        for t in tasks:
            item = _ingest_fcd_worker(t)
            if item is not None:
                results[item["fcd_id"]] = item

    return dict(sorted(results.items()))
