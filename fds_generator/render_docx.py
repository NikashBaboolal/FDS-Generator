"""Config-driven, oxml-optimized Word (.docx) renderer for FDS documents."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

from .config import ProjectConfig
from .ingest_manual import ManualData
from .models import (
    ARCHETYPE_ROWS,
    ConsolidatedLoop,
    LoopArchetype,
    PIDSheet,
)

SHADE_LABEL_XML = f'<w:shd {nsdecls("w")} w:fill="EEF2F6"/>'
SHADE_HDR_XML = f'<w:shd {nsdecls("w")} w:fill="1F4E79"/>'
SHADE_SUBHDR_XML = f'<w:shd {nsdecls("w")} w:fill="D9E2EC"/>'
CELL_MARGINS_XML = (
    f'<w:tcMar {nsdecls("w")}>'
    '<w:top w:w="55" w:type="dxa"/><w:bottom w:w="55" w:type="dxa"/>'
    '<w:left w:w="95" w:type="dxa"/><w:right w:w="95" w:type="dxa"/>'
    "</w:tcMar>"
)
TBL_BORDERS_XML = (
    f'<w:tblBorders {nsdecls("w")}>'
    '<w:top w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
    '<w:left w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
    '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
    '<w:right w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
    '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
    '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
    "</w:tblBorders>"
)


def _add_word_field(paragraph, field_instr: str, font_size: int = 9, bold: bool = False) -> None:
    run = paragraph.add_run()
    run.font.name = "Calibri"
    run.font.size = Pt(font_size)
    run.bold = bold
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {field_instr} "
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(fld_end)


def _style_cell(cell, width_in: float | None = None, shade_xml: str | None = None) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    if width_in is not None:
        tcW = OxmlElement("w:tcW")
        tcW.set(qn("w:w"), str(int(width_in * 1440)))
        tcW.set(qn("w:type"), "dxa")
        tcPr.append(tcW)
    tcPr.append(parse_xml(CELL_MARGINS_XML))
    if shade_xml:
        tcPr.append(parse_xml(shade_xml))


def _apply_table_borders(table) -> None:
    table._tbl.tblPr.append(parse_xml(TBL_BORDERS_XML))


def _set_cell_text(cell, text: str, bold: bool = False, font_size: int = 9, color: RGBColor | None = None) -> None:
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.line_spacing = 1.1
    lines = (text or "").splitlines()
    for idx, ln in enumerate(lines if lines else [""]):
        if idx > 0:
            p = cell.add_paragraph()
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1.1
        run = p.add_run(ln)
        run.font.name = "Calibri"
        run.font.size = Pt(font_size)
        run.bold = bold
        if color:
            run.font.color.rgb = color


def _configure_document(config: ProjectConfig, area_footer_label: str) -> docx.Document:
    doc = docx.Document()
    sec = doc.sections[0]
    sec.top_margin = Inches(0.85)
    sec.bottom_margin = Inches(0.85)
    sec.left_margin = Inches(0.75)
    sec.right_margin = Inches(0.75)
    sec.different_first_page_header_footer = True

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10)
    normal.paragraph_format.space_after = Pt(4)

    for hname, sz, col in [
        ("Heading 1", 15, RGBColor(0x1F, 0x4E, 0x79)),
        ("Heading 2", 12, RGBColor(0x2F, 0x55, 0x97)),
        ("Heading 3", 10.5, RGBColor(0x1B, 0x36, 0x5D)),
    ]:
        st = doc.styles[hname]
        st.font.name = "Calibri"
        st.font.size = Pt(sz)
        st.font.bold = True
        st.font.color.rgb = col
        st.paragraph_format.keep_with_next = True
        st.paragraph_format.space_before = Pt(10 if hname != "Heading 3" else 8)
        st.paragraph_format.space_after = Pt(4)

    fp = sec.footer.paragraphs[0]
    fp.paragraph_format.tab_stops.add_tab_stop(Inches(7.0), WD_TAB_ALIGNMENT.RIGHT)
    r1 = fp.add_run("Page ")
    r1.font.name = "Calibri"
    r1.font.size = Pt(8.5)
    _add_word_field(fp, "PAGE", font_size=8.5)
    r2 = fp.add_run(" of ")
    r2.font.name = "Calibri"
    r2.font.size = Pt(8.5)
    _add_word_field(fp, "NUMPAGES", font_size=8.5)
    r3 = fp.add_run(f"\t{config.company_name} {config.site_name} {area_footer_label} FDS Rev {config.revision}")
    r3.font.name = "Calibri"
    r3.font.size = Pt(8.5)
    r3.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    hp = sec.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hr = hp.add_run(f"{config.company_name} – {config.site_name} | {config.plant_area}")
    hr.font.name = "Calibri"
    hr.font.size = Pt(8.5)
    hr.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    return doc


def _add_front_matter(
    doc: docx.Document,
    config: ProjectConfig,
    doc_title: str,
    subtitle: str,
    file_name: str,
    manual_data: ManualData,
    pid_sheets: List[PIDSheet],
    fcd_meta_rows: List[Tuple[str, str, str, int]],
) -> None:
    for _ in range(4):
        doc.add_paragraph()
    p_co = doc.add_paragraph()
    r_co = p_co.add_run(f"{config.company_name.upper()} – {config.site_name.upper()}")
    r_co.font.size = Pt(14)
    r_co.bold = True
    r_co.font.color.rgb = RGBColor(0x2F, 0x55, 0x97)

    p_pl = doc.add_paragraph()
    r_pl = p_pl.add_run(f"{config.plant_area}\nProject No. {config.project_no}")
    r_pl.font.size = Pt(12)
    r_pl.font.color.rgb = RGBColor(0x44, 0x54, 0x6A)

    doc.add_paragraph()
    p_tt = doc.add_paragraph()
    r_tt = p_tt.add_run(doc_title)
    r_tt.font.size = Pt(24)
    r_tt.bold = True
    r_tt.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)

    p_st = doc.add_paragraph()
    r_st = p_st.add_run(subtitle)
    r_st.font.size = Pt(14)
    r_st.font.color.rgb = RGBColor(0x33, 0x33, 0x33)

    for _ in range(5):
        doc.add_paragraph()
    p_rev = doc.add_paragraph()
    r_rev = p_rev.add_run(
        f"Revision: {config.revision}\nDate: {datetime.now().strftime('%Y-%m-%d')}\nStandard: {config.document_standard}"
    )
    r_rev.font.size = Pt(10.5)
    doc.add_page_break()

    doc.add_heading("Document Control", level=2)
    meta_rows = [
        ("Author", config.author),
        ("File Name", file_name),
        ("Project / Area", f"{config.project_no} / {config.plant_area} ({config.site_name})"),
        ("Created", datetime.now().strftime("%Y-%m-%d")),
        ("Last Edited", "__FIELD_SAVEDATE__"),
        ("Number of Pages", "__FIELD_NUMPAGES__"),
    ]
    tbl_meta = doc.add_table(rows=len(meta_rows), cols=2)
    tbl_meta.alignment = WD_TABLE_ALIGNMENT.LEFT
    _apply_table_borders(tbl_meta)
    for idx, (k, v) in enumerate(meta_rows):
        row = tbl_meta.rows[idx]
        _style_cell(row.cells[0], width_in=1.8, shade_xml=SHADE_LABEL_XML)
        _style_cell(row.cells[1], width_in=5.15)
        _set_cell_text(row.cells[0], k, bold=True)
        if v == "__FIELD_SAVEDATE__":
            _add_word_field(row.cells[1].paragraphs[0], "SAVEDATE")
        elif v == "__FIELD_NUMPAGES__":
            _add_word_field(row.cells[1].paragraphs[0], "NUMPAGES")
        else:
            _set_cell_text(row.cells[1], v)

    doc.add_paragraph()
    rev_tbl = doc.add_table(rows=2, cols=4)
    rev_tbl.alignment = WD_TABLE_ALIGNMENT.LEFT
    _apply_table_borders(rev_tbl)
    headers = ["Version", "Revision Date", "Revision Description", "Author(s)"]
    widths = [0.9, 1.3, 3.15, 1.6]
    for ci, hdr in enumerate(headers):
        _style_cell(rev_tbl.rows[0].cells[ci], width_in=widths[ci], shade_xml=SHADE_HDR_XML)
        _set_cell_text(rev_tbl.rows[0].cells[ci], hdr, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
    vals = [
        f"Rev {config.revision}",
        datetime.now().strftime("%Y-%m-%d"),
        "Initial issue generated from P&IDs, FCDs & OEM Manual",
        config.author,
    ]
    for ci, val in enumerate(vals):
        _style_cell(rev_tbl.rows[1].cells[ci], width_in=widths[ci])
        _set_cell_text(rev_tbl.rows[1].cells[ci], val)

    doc.add_page_break()

    doc.add_heading("Table of Contents", level=2)
    p_toc = doc.add_paragraph()
    _add_word_field(p_toc, 'TOC \\o "1-3" \\h \\z \\u', font_size=10)
    p_hint = doc.add_paragraph()
    rh = p_hint.add_run("(Update field in Microsoft Word via Ctrl+A -> F9 to refresh page numbers.)")
    rh.font.size = Pt(8.5)
    rh.italic = True
    rh.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    doc.add_page_break()

    doc.add_heading("Abbreviations", level=2)
    abbr_tbl = doc.add_table(rows=len(manual_data.abbreviations) + 1, cols=2)
    abbr_tbl.alignment = WD_TABLE_ALIGNMENT.LEFT
    _apply_table_borders(abbr_tbl)
    _style_cell(abbr_tbl.rows[0].cells[0], width_in=1.6, shade_xml=SHADE_HDR_XML)
    _style_cell(abbr_tbl.rows[0].cells[1], width_in=5.35, shade_xml=SHADE_HDR_XML)
    _set_cell_text(abbr_tbl.rows[0].cells[0], "Abbreviation", bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
    _set_cell_text(abbr_tbl.rows[0].cells[1], "Description", bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
    for i, (ab, desc) in enumerate(manual_data.abbreviations, start=1):
        _style_cell(abbr_tbl.rows[i].cells[0], width_in=1.6, shade_xml=SHADE_LABEL_XML)
        _style_cell(abbr_tbl.rows[i].cells[1], width_in=5.35)
        _set_cell_text(abbr_tbl.rows[i].cells[0], ab, bold=True)
        _set_cell_text(abbr_tbl.rows[i].cells[1], desc)

    doc.add_heading("References", level=2)
    ref_rows: List[Tuple[str, str, str]] = [
        (manual_data.doc_no, f"{manual_data.title}", f"{manual_data.revision} ({manual_data.date})".strip(" ()")),
        ("FB-STD", config.function_block_ref_doc, "Reference"),
    ]
    for fcd_id, ftitle, fname, pg_cnt in fcd_meta_rows:
        ref_rows.append((fcd_id, f"Functional Control Diagram – {ftitle} ({pg_cnt} pp.)", fname))
    for psh in pid_sheets:
        ref_rows.append((psh.doc_no, f"P&ID Sheet {psh.page_num}/{len(pid_sheets)} – {psh.title}", f"{psh.revision} ({psh.date})".strip(" ()")))

    ref_tbl = doc.add_table(rows=len(ref_rows) + 1, cols=3)
    ref_tbl.alignment = WD_TABLE_ALIGNMENT.LEFT
    _apply_table_borders(ref_tbl)
    for ci, (hdr, w) in enumerate([("Document / Drawing No.", 1.9), ("Title & Description", 3.65), ("Revision / Source", 1.4)]):
        _style_cell(ref_tbl.rows[0].cells[ci], width_in=w, shade_xml=SHADE_HDR_XML)
        _set_cell_text(ref_tbl.rows[0].cells[ci], hdr, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
    for ri, (c0, c1, c2) in enumerate(ref_rows, start=1):
        _style_cell(ref_tbl.rows[ri].cells[0], width_in=1.9, shade_xml=SHADE_LABEL_XML)
        _style_cell(ref_tbl.rows[ri].cells[1], width_in=3.65)
        _style_cell(ref_tbl.rows[ri].cells[2], width_in=1.4)
        _set_cell_text(ref_tbl.rows[ri].cells[0], c0, bold=True, font_size=8.5)
        _set_cell_text(ref_tbl.rows[ri].cells[1], c1, font_size=8.5)
        _set_cell_text(ref_tbl.rows[ri].cells[2], c2, font_size=8.5)


def _add_nested_table(cell, headers: List[str], widths: List[float], data_rows: List[Tuple[str, ...]]) -> None:
    if not data_rows:
        return
    nt = cell.add_table(rows=len(data_rows) + 1, cols=len(headers))
    nt.alignment = WD_TABLE_ALIGNMENT.LEFT
    _apply_table_borders(nt)
    for ci, hdr in enumerate(headers):
        _style_cell(nt.rows[0].cells[ci], width_in=widths[ci], shade_xml=SHADE_SUBHDR_XML)
        _set_cell_text(nt.rows[0].cells[ci], hdr, bold=True, font_size=8.5)
    for ri, rdata in enumerate(data_rows, start=1):
        for ci, val in enumerate(rdata):
            _style_cell(nt.rows[ri].cells[ci], width_in=widths[ci])
            _set_cell_text(nt.rows[ri].cells[ci], val, font_size=8.5)


def _render_loop_table(doc: docx.Document, loop: ConsolidatedLoop) -> None:
    doc.add_heading(f"{loop.unit_tag} – {loop.description}", level=3)
    row_keys = ARCHETYPE_ROWS[loop.archetype]
    tbl = doc.add_table(rows=len(row_keys), cols=2)
    tbl.alignment = WD_TABLE_ALIGNMENT.LEFT
    _apply_table_borders(tbl)

    for idx, rlabel in enumerate(row_keys):
        row = tbl.rows[idx]
        _style_cell(row.cells[0], width_in=1.55, shade_xml=SHADE_LABEL_XML)
        _style_cell(row.cells[1], width_in=5.40)
        _set_cell_text(row.cells[0], rlabel, bold=True, font_size=9)
        content = loop.rows.get(rlabel, "Per FCD / P&ID design.")
        _set_cell_text(row.cells[1], content, font_size=9)

        if rlabel == "Limits & Alarms" and loop.archetype == LoopArchetype.ON_OFF_VALVE and loop.valve_delays:
            _add_nested_table(row.cells[1], ["Limit", "Alarm Delay"], [3.4, 1.7], loop.valve_delays)
        elif rlabel == "Limits & Alarms" and loop.limits_alarms:
            _add_nested_table(
                row.cells[1],
                ["Limit", "Value", "Hysteresis", "Alarm", "Alarm Delay", "Block"],
                [1.15, 0.95, 0.75, 0.85, 0.75, 0.65],
                [(a.limit, a.value, a.hysteresis, a.alarm, a.delay, a.block) for a in loop.limits_alarms],
            )
        elif rlabel in ("States & Alarms", "Alarms") and loop.state_alarms:
            _add_nested_table(
                row.cells[1],
                ["State", "Alarm", "Alarm Delay", "Block"],
                [2.1, 1.1, 0.9, 1.0],
                [(s.state, s.alarm, s.delay, s.block) for s in loop.state_alarms],
            )

    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(0)
    p_sp.paragraph_format.space_after = Pt(4)


def _add_general_and_process_sections(
    doc: docx.Document,
    config: ProjectConfig,
    manual_data: ManualData,
    included_fcds: List[str],
) -> None:
    doc.add_page_break()
    doc.add_heading("General Process Description", level=1)

    intro = config.manual_config.general_overview_intro or (
        f"This Functional Design Specification defines the process control, interlock, and monitoring philosophy for "
        f"{config.company_name} – {config.site_name} ({config.plant_area}, Project {config.project_no})."
    )
    doc.add_paragraph(intro)

    if manual_data.design_basis:
        dtbl = doc.add_table(rows=len(manual_data.design_basis) + 1, cols=2)
        dtbl.alignment = WD_TABLE_ALIGNMENT.LEFT
        _apply_table_borders(dtbl)
        _style_cell(dtbl.rows[0].cells[0], width_in=2.2, shade_xml=SHADE_HDR_XML)
        _style_cell(dtbl.rows[0].cells[1], width_in=4.75, shade_xml=SHADE_HDR_XML)
        _set_cell_text(dtbl.rows[0].cells[0], "Design Parameter", bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
        _set_cell_text(dtbl.rows[0].cells[1], f"Specification ({manual_data.doc_no})", bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
        for i, (k, v) in enumerate(manual_data.design_basis, start=1):
            _style_cell(dtbl.rows[i].cells[0], width_in=2.2, shade_xml=SHADE_LABEL_XML)
            _style_cell(dtbl.rows[i].cells[1], width_in=4.75)
            _set_cell_text(dtbl.rows[i].cells[0], k, bold=True)
            _set_cell_text(dtbl.rows[i].cells[1], v)

    if manual_data.general_overview and manual_data.general_overview != intro:
        for para in manual_data.general_overview.split("\n"):
            s = para.strip()
            if not s or s.startswith("**"):
                continue
            doc.add_paragraph(s)

    doc.add_heading("Process Description, Equipment and Instrumentation", level=1)
    for fcd_id in included_fcds:
        sub_cfg = config.subsystems.get(fcd_id)
        sub_title = sub_cfg.title if sub_cfg else fcd_id
        chaps = sub_cfg.manual_chapters if sub_cfg else []
        doc.add_heading(f"{fcd_id} – {sub_title}", level=2)
        narr_parts = []
        for ch in chaps:
            if ch in manual_data.chapter_narratives and manual_data.chapter_narratives[ch]:
                narr_parts.append(f"[OEM Manual Ch. {ch}]\n{manual_data.chapter_narratives[ch]}")
        if narr_parts:
            for block in "\n\n".join(narr_parts).split("\n"):
                s = block.strip()
                if not s:
                    continue
                if s.startswith("**") and s.endswith("**"):
                    p = doc.add_paragraph()
                    r = p.add_run(s.strip("*"))
                    r.bold = True
                    r.font.size = Pt(10)
                else:
                    doc.add_paragraph(s)
        else:
            doc.add_paragraph(
                f"Subsystem instrumentation, motor drives, valves, and interlocks for {sub_title} follow "
                f"Functional Control Diagram {fcd_id} and associated P&ID sheets listed in References."
            )

    doc.add_heading("General Control Considerations", level=1)
    doc.add_paragraph(
        f"The following plant-wide DCS, CLC, and Safety Related System (SIS / SRS) design rules apply uniformly across "
        f"{config.plant_area} unless explicitly overridden within an individual loop specification table:"
    )
    for title, desc in config.general_control_considerations:
        p = doc.add_paragraph(style="List Bullet")
        r_t = p.add_run(f"{title}: ")
        r_t.bold = True
        p.add_run(desc)


def render_fds_document(
    output_path: str,
    config: ProjectConfig,
    doc_title: str,
    subtitle: str,
    area_footer_label: str,
    manual_data: ManualData,
    pid_sheets: List[PIDSheet],
    fcd_results: Dict[str, dict],
    loops_by_fcd: Dict[str, List[ConsolidatedLoop]],
    target_fcds: Optional[List[str]] = None,
) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    included_fcds = target_fcds if target_fcds is not None else sorted(loops_by_fcd.keys())

    fcd_meta_rows: List[Tuple[str, str, str, int]] = []
    for fcd_id in included_fcds:
        sub_cfg = config.subsystems.get(fcd_id)
        sub_title = sub_cfg.title if sub_cfg else fcd_id
        fdata = fcd_results[fcd_id]
        fcd_meta_rows.append((fcd_id, sub_title, fdata["filename"], fdata["total_pages"]))

    legend_set = set(config.tag_patterns.legend_doc_nos)
    if target_fcds and len(target_fcds) == 1:
        used_pids = {p for lp in loops_by_fcd[target_fcds[0]] for p in lp.pid_refs}
        relevant_pids = [sh for sh in pid_sheets if sh.doc_no in used_pids or sh.doc_no in legend_set] or pid_sheets
    else:
        relevant_pids = pid_sheets

    doc = _configure_document(config, area_footer_label)
    _add_front_matter(
        doc=doc,
        config=config,
        doc_title=doc_title,
        subtitle=subtitle,
        file_name=os.path.basename(output_path),
        manual_data=manual_data,
        pid_sheets=relevant_pids,
        fcd_meta_rows=fcd_meta_rows,
    )
    _add_general_and_process_sections(doc, config, manual_data, included_fcds)

    doc.add_page_break()
    doc.add_heading("Loop Descriptions", level=1)

    for fcd_id in included_fcds:
        sub_cfg = config.subsystems.get(fcd_id)
        sub_title = sub_cfg.title if sub_cfg else fcd_id
        loops = loops_by_fcd.get(fcd_id, [])
        doc.add_heading(f"{fcd_id} – {sub_title} ({len(loops)} Loops)", level=2)
        for lp in loops:
            _render_loop_table(doc, lp)

    doc.save(output_path)
    return output_path
