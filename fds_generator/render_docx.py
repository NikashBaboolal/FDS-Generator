"""High-speed, UI/UX-optimised Word (.docx) renderer with company logo & guideline support."""

from __future__ import annotations

import os
from collections import Counter
from copy import deepcopy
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


def _hex_to_rgb(hex_str: str, fallback: Tuple[int, int, int] = (15, 44, 89)) -> RGBColor:
    s = (hex_str or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return RGBColor(int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return RGBColor(*fallback)


class _StyleKit:
    """Pre-compiled oxml prototypes so large FDS tables render via fast deepcopy."""

    def __init__(self, config: ProjectConfig, printable_w_in: float):
        br = config.branding
        self.font = br.font_family or "Segoe UI"
        self.c_primary = br.primary_color or "0F2C59"
        self.c_secondary = br.secondary_color or "1E4E79"
        self.c_accent = br.accent_color or "0D9488"
        self.c_srs = br.srs_accent_color or "B91C1C"
        self.c_tint = br.surface_tint or "F4F7FA"
        self.c_border = br.border_color or "D6DEE6"
        self.printable_w_in = printable_w_in

        self.rgb_primary = _hex_to_rgb(self.c_primary, (15, 44, 89))
        self.rgb_secondary = _hex_to_rgb(self.c_secondary, (30, 78, 121))
        self.rgb_accent = _hex_to_rgb(self.c_accent, (13, 148, 136))
        self.rgb_srs = _hex_to_rgb(self.c_srs, (185, 28, 28))
        self.rgb_muted = RGBColor(0x5A, 0x67, 0x72)
        self.rgb_text = RGBColor(0x1F, 0x29, 0x37)

        self.tbl_borders = parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            f'<w:top w:val="single" w:sz="4" w:space="0" w:color="{self.c_border}"/>'
            f'<w:left w:val="single" w:sz="4" w:space="0" w:color="{self.c_border}"/>'
            f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="{self.c_border}"/>'
            f'<w:right w:val="single" w:sz="4" w:space="0" w:color="{self.c_border}"/>'
            f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{self.c_border}"/>'
            f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{self.c_border}"/>'
            "</w:tblBorders>"
        )
        self.tbl_borders_none = parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            '<w:top w:val="none"/><w:left w:val="none"/><w:bottom w:val="none"/>'
            '<w:right w:val="none"/><w:insideH w:val="none"/><w:insideV w:val="none"/>'
            "</w:tblBorders>"
        )
        self.cell_margins = parse_xml(
            f'<w:tcMar {nsdecls("w")}>'
            '<w:top w:w="65" w:type="dxa"/><w:bottom w:w="65" w:type="dxa"/>'
            '<w:left w:w="110" w:type="dxa"/><w:right w:w="110" w:type="dxa"/>'
            "</w:tcMar>"
        )
        self.shd_label = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{self.c_tint}"/>')
        self.shd_hdr = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{self.c_primary}"/>')
        self.shd_subhdr = parse_xml(f'<w:shd {nsdecls("w")} w:fill="E6EEF5"/>')
        self.shd_zebra = parse_xml(f'<w:shd {nsdecls("w")} w:fill="FAFCFE"/>')
        self.shd_srs = parse_xml(f'<w:shd {nsdecls("w")} w:fill="FEF2F2"/>')
        self.cant_split = parse_xml(f'<w:cantSplit {nsdecls("w")}/>')
        self.tbl_header = parse_xml(f'<w:tblHeader {nsdecls("w")}/>')


def _add_word_field(paragraph, field_instr: str, font_name: str, font_size: float = 9.0, bold: bool = False) -> None:
    run = paragraph.add_run()
    run.font.name = font_name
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


def _add_para_bottom_border(paragraph, hex_color: str, sz: str = "6") -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:bottom w:val="single" w:sz="{sz}" w:space="4" w:color="{hex_color}"/>'
        "</w:pBdr>"
    )
    pPr.append(pBdr)


def _add_para_top_border(paragraph, hex_color: str, sz: str = "4") -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="{sz}" w:space="4" w:color="{hex_color}"/>'
        "</w:pBdr>"
    )
    pPr.append(pBdr)


def _oxml_paragraph(
    text: str,
    font_name: str,
    font_size: float = 9.0,
    bold: bool = False,
    color_hex: str | None = None,
    space_after_twips: int = 30,
) -> OxmlElement:
    p = OxmlElement("w:p")
    pPr = OxmlElement("w:pPr")
    spacing = OxmlElement("w:spacing")
    spacing.set(qn("w:before"), "15")
    spacing.set(qn("w:after"), str(space_after_twips))
    spacing.set(qn("w:line"), "260")
    spacing.set(qn("w:lineRule"), "auto")
    pPr.append(spacing)
    p.append(pPr)

    r = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    rFonts = OxmlElement("w:rFonts")
    rFonts.set(qn("w:ascii"), font_name)
    rFonts.set(qn("w:hAnsi"), font_name)
    rFonts.set(qn("w:cs"), font_name)
    rPr.append(rFonts)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(int(font_size * 2)))
    szCs = OxmlElement("w:szCs")
    szCs.set(qn("w:val"), str(int(font_size * 2)))
    rPr.append(sz)
    rPr.append(szCs)
    if bold:
        rPr.append(OxmlElement("w:b"))
    if color_hex:
        col = OxmlElement("w:color")
        col.set(qn("w:val"), color_hex)
        rPr.append(col)
    r.append(rPr)

    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    r.append(t)
    p.append(r)
    return p


def _build_oxml_table(
    kit: _StyleKit,
    col_widths_in: List[float],
    rows_data: List[Tuple[List[str], Optional[OxmlElement], bool, Optional[str], float]],
    borders: Optional[OxmlElement] = None,
) -> OxmlElement:
    """Fast pure-oxml table builder.

    Each item in rows_data is: (cell_texts, row_shade_el_or_None, is_header_row, text_color_hex_or_None, font_size)
    or when cell_texts has 2 columns and row_shade_el is None, label col gets kit.shd_label automatically if requested.
    """
    tbl = OxmlElement("w:tbl")
    tblPr = OxmlElement("w:tblPr")
    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:w"), str(int(sum(col_widths_in) * 1440)))
    tblW.set(qn("w:type"), "dxa")
    tblPr.append(tblW)
    tblLayout = OxmlElement("w:tblLayout")
    tblLayout.set(qn("w:type"), "fixed")
    tblPr.append(tblLayout)
    tblPr.append(deepcopy(borders if borders is not None else kit.tbl_borders))
    tbl.append(tblPr)

    tblGrid = OxmlElement("w:tblGrid")
    for w in col_widths_in:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(int(w * 1440)))
        tblGrid.append(gc)
    tbl.append(tblGrid)

    for cell_texts, row_shd, is_hdr, txt_col, fsz in rows_data:
        tr = OxmlElement("w:tr")
        trPr = OxmlElement("w:trPr")
        trPr.append(deepcopy(kit.cant_split))
        if is_hdr:
            trPr.append(deepcopy(kit.tbl_header))
        tr.append(trPr)

        for ci, ctext in enumerate(cell_texts):
            tc = OxmlElement("w:tc")
            tcPr = OxmlElement("w:tcPr")
            tcW = OxmlElement("w:tcW")
            tcW.set(qn("w:w"), str(int(col_widths_in[ci] * 1440)))
            tcW.set(qn("w:type"), "dxa")
            tcPr.append(tcW)
            tcPr.append(deepcopy(kit.cell_margins))
            if row_shd is not None:
                tcPr.append(deepcopy(row_shd))
            tc.append(tcPr)

            lines = (ctext or "").splitlines() or [""]
            for ln in lines:
                tc.append(
                    _oxml_paragraph(
                        ln,
                        font_name=kit.font,
                        font_size=fsz,
                        bold=is_hdr or (ci == 0 and row_shd is kit.shd_label),
                        color_hex=txt_col,
                    )
                )
            tr.append(tc)
        tbl.append(tr)
    return tbl


def _style_cell(cell, kit: _StyleKit, width_in: float | None = None, shade_el=None) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    if width_in is not None:
        tcW = OxmlElement("w:tcW")
        tcW.set(qn("w:w"), str(int(width_in * 1440)))
        tcW.set(qn("w:type"), "dxa")
        tcPr.append(tcW)
    tcPr.append(deepcopy(kit.cell_margins))
    if shade_el is not None:
        tcPr.append(deepcopy(shade_el))


def _set_cell_text(cell, kit: _StyleKit, text: str, bold: bool = False, font_size: float = 9.0, color: RGBColor | None = None) -> None:
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.line_spacing = 1.12
    lines = (text or "").splitlines()
    for idx, ln in enumerate(lines if lines else [""]):
        if idx > 0:
            p = cell.add_paragraph()
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1.12
        run = p.add_run(ln)
        run.font.name = kit.font
        run.font.size = Pt(font_size)
        run.bold = bold
        if color:
            run.font.color.rgb = color


def _configure_document(
    config: ProjectConfig,
    area_footer_label: str,
    logo_abs_path: str,
    ref_docx_abs_path: str,
) -> Tuple[docx.Document, _StyleKit]:
    using_ref = bool(ref_docx_abs_path and os.path.exists(ref_docx_abs_path))
    if using_ref:
        doc = docx.Document(ref_docx_abs_path)
        body = doc.element.body
        for child in list(body):
            if not child.tag.endswith("}sectPr"):
                body.remove(child)
        sec = doc.sections[0]
    else:
        doc = docx.Document()
        sec = doc.sections[0]
        if config.branding.page_size == "LETTER":
            sec.page_width = Inches(8.5)
            sec.page_height = Inches(11.0)
        else:
            sec.page_width = Inches(8.27)
            sec.page_height = Inches(11.69)
        sec.top_margin = Inches(0.8)
        sec.bottom_margin = Inches(0.8)
        sec.left_margin = Inches(0.72)
        sec.right_margin = Inches(0.72)

    sec.different_first_page_header_footer = True
    printable_w_in = max(5.8, (sec.page_width.inches - sec.left_margin.inches - sec.right_margin.inches))
    kit = _StyleKit(config, printable_w_in)

    if not using_ref:
        normal = doc.styles["Normal"]
        normal.font.name = kit.font
        normal.font.size = Pt(10)
        normal.font.color.rgb = kit.rgb_text
        normal.paragraph_format.space_after = Pt(4)

        for hname, sz, col in [
            ("Heading 1", 15, kit.rgb_primary),
            ("Heading 2", 12, kit.rgb_secondary),
            ("Heading 3", 10.5, kit.rgb_primary),
        ]:
            st = doc.styles[hname]
            st.font.name = kit.font
            st.font.size = Pt(sz)
            st.font.bold = True
            st.font.color.rgb = col
            st.paragraph_format.keep_with_next = True
            st.paragraph_format.space_before = Pt(11 if hname != "Heading 3" else 8)
            st.paragraph_format.space_after = Pt(3)

    # Clear & build crisp Running Footer
    for p in list(sec.footer.paragraphs[1:]):
        p._element.getparent().remove(p._element)
    fp = sec.footer.paragraphs[0]
    fp.text = ""
    fp.paragraph_format.tab_stops.add_tab_stop(Inches(printable_w_in), WD_TAB_ALIGNMENT.RIGHT)
    _add_para_top_border(fp, kit.c_border, sz="4")
    r1 = fp.add_run("Page ")
    r1.font.name = kit.font
    r1.font.size = Pt(8.5)
    r1.font.color.rgb = kit.rgb_muted
    _add_word_field(fp, "PAGE", kit.font, font_size=8.5)
    r2 = fp.add_run(" of ")
    r2.font.name = kit.font
    r2.font.size = Pt(8.5)
    r2.font.color.rgb = kit.rgb_muted
    _add_word_field(fp, "NUMPAGES", kit.font, font_size=8.5)
    r3 = fp.add_run(f"\t{config.company_name} {config.site_name} {area_footer_label} FDS Rev {config.revision}")
    r3.font.name = kit.font
    r3.font.size = Pt(8.5)
    r3.font.color.rgb = kit.rgb_muted

    # Clear & build Running Header (with optional scaled Company Logo on left)
    for tbl in list(sec.header.tables):
        tbl._element.getparent().remove(tbl._element)
    for p in list(sec.header.paragraphs[1:]):
        p._element.getparent().remove(p._element)
    hp = sec.header.paragraphs[0]
    hp.text = ""
    has_logo = bool(logo_abs_path and os.path.exists(logo_abs_path))
    if has_logo:
        htbl = sec.header.add_table(rows=1, cols=2, width=Inches(printable_w_in))
        htbl._tbl.tblPr.append(deepcopy(kit.tbl_borders_none))
        c_left, c_right = htbl.rows[0].cells[0], htbl.rows[0].cells[1]
        _style_cell(c_left, kit, width_in=1.5)
        _style_cell(c_right, kit, width_in=printable_w_in - 1.5)
        pl = c_left.paragraphs[0]
        pl.paragraph_format.space_before = Pt(0)
        pl.paragraph_format.space_after = Pt(2)
        pl.add_run().add_picture(logo_abs_path, width=Inches(config.branding.logo_width_header_in))
        pr = c_right.paragraphs[0]
        pr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        pr.paragraph_format.space_before = Pt(2)
        pr.paragraph_format.space_after = Pt(2)
        hr = pr.add_run(f"{config.company_name} – {config.site_name} | {config.plant_area}")
        hr.font.name = kit.font
        hr.font.size = Pt(8.5)
        hr.font.color.rgb = kit.rgb_muted
        hp._element.getparent().remove(hp._element)
    else:
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        _add_para_bottom_border(hp, kit.c_border, sz="4")
        hr = hp.add_run(f"{config.company_name} – {config.site_name} | {config.plant_area}")
        hr.font.name = kit.font
        hr.font.size = Pt(8.5)
        hr.font.color.rgb = kit.rgb_muted

    return doc, kit


def _add_front_matter(
    doc: docx.Document,
    kit: _StyleKit,
    config: ProjectConfig,
    doc_title: str,
    subtitle: str,
    file_name: str,
    manual_data: ManualData,
    pid_sheets: List[PIDSheet],
    fcd_meta_rows: List[Tuple[str, str, str, int]],
    total_loops: int,
    srs_loops: int,
    logo_abs_path: str,
) -> None:
    pw = kit.printable_w_in

    # Top brand accent rule on Cover Page
    p_bar = doc.add_paragraph()
    _add_para_bottom_border(p_bar, kit.c_primary, sz="24")

    if logo_abs_path and os.path.exists(logo_abs_path):
        p_logo = doc.add_paragraph()
        p_logo.paragraph_format.space_before = Pt(18)
        p_logo.paragraph_format.space_after = Pt(14)
        p_logo.add_run().add_picture(logo_abs_path, width=Inches(config.branding.logo_width_cover_in))
    else:
        for _ in range(3):
            doc.add_paragraph()

    p_co = doc.add_paragraph()
    p_co.paragraph_format.space_before = Pt(12)
    r_co = p_co.add_run(f"{config.company_name.upper()}  |  {config.site_name.upper()}")
    r_co.font.name = kit.font
    r_co.font.size = Pt(12)
    r_co.bold = True
    r_co.font.color.rgb = kit.rgb_accent

    p_tt = doc.add_paragraph()
    p_tt.paragraph_format.space_before = Pt(8)
    p_tt.paragraph_format.space_after = Pt(6)
    r_tt = p_tt.add_run(doc_title)
    r_tt.font.name = kit.font
    r_tt.font.size = Pt(26)
    r_tt.bold = True
    r_tt.font.color.rgb = kit.rgb_primary

    p_st = doc.add_paragraph()
    p_st.paragraph_format.space_after = Pt(24)
    r_st = p_st.add_run(subtitle)
    r_st.font.name = kit.font
    r_st.font.size = Pt(13)
    r_st.font.color.rgb = kit.rgb_secondary
    _add_para_bottom_border(p_st, kit.c_accent, sz="10")

    # Clean Cover Metadata Card
    cover_rows = [
        (["Project Number", config.project_no], kit.shd_label, False, None, 9.5),
        (["Plant / Area", config.plant_area], kit.shd_zebra, False, None, 9.5),
        (["Revision & Issue Date", f"Revision {config.revision}  ({datetime.now().strftime('%Y-%m-%d')})"], kit.shd_label, False, None, 9.5),
        (["Engineering Standard", config.document_standard], kit.shd_zebra, False, None, 9.5),
        (["Document Scope", f"{len(fcd_meta_rows)} Subsystem(s) · {total_loops} Loops ({srs_loops} SRS/SIS)"], kit.shd_label, False, None, 9.5),
        (["Prepared By", config.author], kit.shd_zebra, False, None, 9.5),
    ]
    doc._body._body.append(_build_oxml_table(kit, [2.0, pw - 2.0], cover_rows))
    doc.add_page_break()

    # Document Control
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
    tbl_meta._tbl.tblPr.append(deepcopy(kit.tbl_borders))
    for idx, (k, v) in enumerate(meta_rows):
        row = tbl_meta.rows[idx]
        row._tr.get_or_add_trPr().append(deepcopy(kit.cant_split))
        _style_cell(row.cells[0], kit, width_in=1.8, shade_el=kit.shd_label)
        _style_cell(row.cells[1], kit, width_in=pw - 1.8)
        _set_cell_text(row.cells[0], kit, k, bold=True)
        if v == "__FIELD_SAVEDATE__":
            _add_word_field(row.cells[1].paragraphs[0], "SAVEDATE", kit.font)
        elif v == "__FIELD_NUMPAGES__":
            _add_word_field(row.cells[1].paragraphs[0], "NUMPAGES", kit.font)
        else:
            _set_cell_text(row.cells[1], kit, v)

    doc.add_paragraph()
    rev_rows = [
        (["Version", "Revision Date", "Revision Description", "Author(s)"], kit.shd_hdr, True, "FFFFFF", 9.0),
        ([f"Rev {config.revision}", datetime.now().strftime("%Y-%m-%d"), "Initial issue generated from P&IDs, FCDs & OEM Manual", config.author], None, False, None, 9.0),
    ]
    doc._body._body.append(_build_oxml_table(kit, [0.9, 1.25, pw - 3.65, 1.5], rev_rows))
    doc.add_page_break()

    # Table of Contents
    doc.add_heading("Table of Contents", level=2)
    p_toc = doc.add_paragraph()
    _add_word_field(p_toc, 'TOC \\o "1-3" \\h \\z \\u', kit.font, font_size=10)
    p_hint = doc.add_paragraph()
    rh = p_hint.add_run("(In Microsoft Word, press Ctrl+A then F9 to refresh page numbers.)")
    rh.font.name = kit.font
    rh.font.size = Pt(8.5)
    rh.italic = True
    rh.font.color.rgb = kit.rgb_muted
    doc.add_page_break()

    # Abbreviations
    doc.add_heading("Abbreviations", level=2)
    abbr_rows = [(["Abbreviation", "Description"], kit.shd_hdr, True, "FFFFFF", 9.0)]
    for i, (ab, desc) in enumerate(manual_data.abbreviations):
        abbr_rows.append(([ab, desc], kit.shd_zebra if i % 2 else None, False, None, 8.8))
    doc._body._body.append(_build_oxml_table(kit, [1.55, pw - 1.55], abbr_rows))

    # References
    doc.add_heading("References", level=2)
    ref_rows = [(["Document / Drawing No.", "Title & Description", "Revision / Source"], kit.shd_hdr, True, "FFFFFF", 8.8)]
    ref_items: List[Tuple[str, str, str]] = [
        (manual_data.doc_no, manual_data.title, f"{manual_data.revision} ({manual_data.date})".strip(" ()")),
        ("FB-STD", config.function_block_ref_doc, "Reference"),
    ]
    for fcd_id, ftitle, fname, pg_cnt in fcd_meta_rows:
        ref_items.append((fcd_id, f"Functional Control Diagram – {ftitle} ({pg_cnt} pp.)", fname))
    for psh in pid_sheets:
        ref_items.append((psh.doc_no, f"P&ID Sheet {psh.page_num}/{len(pid_sheets)} – {psh.title}", f"{psh.revision} ({psh.date})".strip(" ()")))
    for i, (c0, c1, c2) in enumerate(ref_items):
        ref_rows.append(([c0, c1, c2], kit.shd_zebra if i % 2 else None, False, None, 8.5))
    doc._body._body.append(_build_oxml_table(kit, [1.85, pw - 3.25, 1.4], ref_rows))


def _add_executive_dashboard(
    doc: docx.Document,
    kit: _StyleKit,
    loops_by_fcd: Dict[str, List[ConsolidatedLoop]],
    included_fcds: List[str],
    pid_count: int,
) -> None:
    pw = kit.printable_w_in
    all_loops = [lp for fid in included_fcds for lp in loops_by_fcd.get(fid, [])]
    srs_count = sum(1 for lp in all_loops if lp.is_srs)
    arch_counts = Counter(lp.archetype.value for lp in all_loops)

    doc.add_heading("Executive Summary – Control Scope", level=2)
    kpi_rows = [
        (["Subsystems Covered", "Consolidated Loops", "SRS / SIS Safety Loops", "P&IDs Referenced"], kit.shd_hdr, True, "FFFFFF", 9.0),
        ([str(len(included_fcds)), str(len(all_loops)), str(srs_count), str(pid_count)], kit.shd_label, False, None, 10.5),
    ]
    q = pw / 4.0
    doc._body._body.append(_build_oxml_table(kit, [q, q, q, q], kpi_rows))

    doc.add_paragraph()
    arch_rows = [(["Loop Archetype", "Count", "Share (%)"], kit.shd_subhdr, True, None, 8.8)]
    total = max(1, len(all_loops))
    for i, (arch, cnt) in enumerate(sorted(arch_counts.items(), key=lambda x: (-x[1], x[0]))):
        arch_rows.append(([arch, str(cnt), f"{(cnt / total) * 100:.1f}%"], kit.shd_zebra if i % 2 else None, False, None, 8.8))
    doc._body._body.append(_build_oxml_table(kit, [pw - 2.0, 1.0, 1.0], arch_rows))


def _build_nested_oxml_table(
    kit: _StyleKit,
    headers: List[str],
    widths: List[float],
    data_rows: List[Tuple[str, ...]],
) -> OxmlElement:
    rows = [(headers, kit.shd_subhdr, True, None, 8.3)]
    for i, rdata in enumerate(data_rows):
        rows.append((list(rdata), kit.shd_zebra if i % 2 else None, False, None, 8.3))
    return _build_oxml_table(kit, widths, rows)


def _render_loop_card(doc: docx.Document, kit: _StyleKit, loop: ConsolidatedLoop) -> None:
    """Render Heading 3 + compact archetype badge + pure-oxml Prescribed Specification Table."""
    h = doc.add_heading(f"{loop.unit_tag} – {loop.description}", level=3)
    _add_para_bottom_border(h, kit.c_srs if loop.is_srs else kit.c_border, sz="6" if loop.is_srs else "4")

    # Compact metadata badge line
    p_badge = doc.add_paragraph()
    p_badge.paragraph_format.space_before = Pt(0)
    p_badge.paragraph_format.space_after = Pt(3)
    p_badge.paragraph_format.keep_with_next = True
    sh_str = f"Sh. {loop.sheet_numbers[0]}" if len(loop.sheet_numbers) == 1 else f"Sh. {loop.sheet_numbers[0]}–{loop.sheet_numbers[-1]}"
    r_arch = p_badge.add_run(f"[{loop.archetype.value.upper()}]  ")
    r_arch.font.name = kit.font
    r_arch.font.size = Pt(8.0)
    r_arch.bold = True
    r_arch.font.color.rgb = kit.rgb_srs if loop.is_srs else kit.rgb_accent

    meta_txt = f"{loop.fcd_id} ({sh_str})"
    if loop.pid_refs:
        meta_txt += f"  ·  P&ID: {', '.join(loop.pid_refs[:4])}"
    if loop.is_srs:
        meta_txt += "  ·  SAFETY-RELATED (SRS / SIS)"
    r_meta = p_badge.add_run(meta_txt)
    r_meta.font.name = kit.font
    r_meta.font.size = Pt(8.0)
    r_meta.font.color.rgb = kit.rgb_srs if loop.is_srs else kit.rgb_muted

    pw = kit.printable_w_in
    w_lbl = 1.55
    w_val = pw - w_lbl
    row_keys = ARCHETYPE_ROWS[loop.archetype]

    tbl = OxmlElement("w:tbl")
    tblPr = OxmlElement("w:tblPr")
    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:w"), str(int(pw * 1440)))
    tblW.set(qn("w:type"), "dxa")
    tblPr.append(tblW)
    tblLayout = OxmlElement("w:tblLayout")
    tblLayout.set(qn("w:type"), "fixed")
    tblPr.append(tblLayout)
    tblPr.append(deepcopy(kit.tbl_borders))
    tbl.append(tblPr)

    tblGrid = OxmlElement("w:tblGrid")
    for w in (w_lbl, w_val):
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(int(w * 1440)))
        tblGrid.append(gc)
    tbl.append(tblGrid)

    for rlabel in row_keys:
        tr = OxmlElement("w:tr")
        trPr = OxmlElement("w:trPr")
        trPr.append(deepcopy(kit.cant_split))
        tr.append(trPr)

        # Label cell
        tc0 = OxmlElement("w:tc")
        tcPr0 = OxmlElement("w:tcPr")
        tcW0 = OxmlElement("w:tcW")
        tcW0.set(qn("w:w"), str(int(w_lbl * 1440)))
        tcW0.set(qn("w:type"), "dxa")
        tcPr0.append(tcW0)
        tcPr0.append(deepcopy(kit.cell_margins))
        tcPr0.append(deepcopy(kit.shd_srs if (loop.is_srs and rlabel == "Interlocks") else kit.shd_label))
        tc0.append(tcPr0)
        tc0.append(_oxml_paragraph(rlabel, kit.font, font_size=8.8, bold=True, color_hex=kit.c_primary))
        tr.append(tc0)

        # Content cell
        tc1 = OxmlElement("w:tc")
        tcPr1 = OxmlElement("w:tcPr")
        tcW1 = OxmlElement("w:tcW")
        tcW1.set(qn("w:w"), str(int(w_val * 1440)))
        tcW1.set(qn("w:type"), "dxa")
        tcPr1.append(tcW1)
        tcPr1.append(deepcopy(kit.cell_margins))
        tc1.append(tcPr1)

        content = loop.rows.get(rlabel, "Per FCD / P&ID design.")
        for ln in (content.splitlines() or [""]):
            tc1.append(_oxml_paragraph(ln, kit.font, font_size=8.8))

        nested_w = w_val - 0.18
        if rlabel == "Limits & Alarms" and loop.archetype == LoopArchetype.ON_OFF_VALVE and loop.valve_delays:
            tc1.append(_build_nested_oxml_table(kit, ["Limit", "Alarm Delay"], [nested_w * 0.68, nested_w * 0.32], loop.valve_delays))
            tc1.append(_oxml_paragraph("", kit.font, font_size=4.0, space_after_twips=0))
        elif rlabel == "Limits & Alarms" and loop.limits_alarms:
            col_ws = [nested_w * 0.22, nested_w * 0.18, nested_w * 0.14, nested_w * 0.16, nested_w * 0.15, nested_w * 0.15]
            tc1.append(
                _build_nested_oxml_table(
                    kit,
                    ["Limit", "Value", "Hysteresis", "Alarm", "Alarm Delay", "Block"],
                    col_ws,
                    [(a.limit, a.value, a.hysteresis, a.alarm, a.delay, a.block) for a in loop.limits_alarms],
                )
            )
            tc1.append(_oxml_paragraph("", kit.font, font_size=4.0, space_after_twips=0))
        elif rlabel in ("States & Alarms", "Alarms") and loop.state_alarms:
            col_ws = [nested_w * 0.42, nested_w * 0.22, nested_w * 0.18, nested_w * 0.18]
            tc1.append(
                _build_nested_oxml_table(
                    kit,
                    ["State", "Alarm", "Alarm Delay", "Block"],
                    col_ws,
                    [(s.state, s.alarm, s.delay, s.block) for s in loop.state_alarms],
                )
            )
            tc1.append(_oxml_paragraph("", kit.font, font_size=4.0, space_after_twips=0))

        tr.append(tc1)
        tbl.append(tr)

    doc._body._body.append(tbl)
    doc._body._body.append(_oxml_paragraph("", kit.font, font_size=5.0, space_after_twips=60))


def _add_general_and_process_sections(
    doc: docx.Document,
    kit: _StyleKit,
    config: ProjectConfig,
    manual_data: ManualData,
    included_fcds: List[str],
) -> None:
    pw = kit.printable_w_in
    doc.add_page_break()
    doc.add_heading("General Process Description", level=1)

    intro = config.manual_config.general_overview_intro or (
        f"This Functional Design Specification defines the process control, interlock, and monitoring philosophy for "
        f"{config.company_name} – {config.site_name} ({config.plant_area}, Project {config.project_no})."
    )
    doc.add_paragraph(intro)

    if manual_data.design_basis:
        db_rows = [(["Design Parameter", f"Specification ({manual_data.doc_no})"], kit.shd_hdr, True, "FFFFFF", 9.0)]
        for i, (k, v) in enumerate(manual_data.design_basis):
            db_rows.append(([k, v], kit.shd_zebra if i % 2 else None, False, None, 9.0))
        doc._body._body.append(_build_oxml_table(kit, [2.15, pw - 2.15], db_rows))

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
                    r.font.name = kit.font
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
        r_t.font.name = kit.font
        r_d = p.add_run(desc)
        r_d.font.name = kit.font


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
    config_base_dir: str = "",
) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    included_fcds = target_fcds if target_fcds is not None else sorted(loops_by_fcd.keys())

    logo_abs = config.resolve_path(config.branding.logo_path, config_base_dir) if config.branding.logo_path else ""
    ref_abs = config.resolve_path(config.branding.reference_docx, config_base_dir) if config.branding.reference_docx else ""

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

    all_target_loops = [lp for fid in included_fcds for lp in loops_by_fcd.get(fid, [])]
    srs_loops = sum(1 for lp in all_target_loops if lp.is_srs)

    doc, kit = _configure_document(config, area_footer_label, logo_abs, ref_abs)
    _add_front_matter(
        doc=doc,
        kit=kit,
        config=config,
        doc_title=doc_title,
        subtitle=subtitle,
        file_name=os.path.basename(output_path),
        manual_data=manual_data,
        pid_sheets=relevant_pids,
        fcd_meta_rows=fcd_meta_rows,
        total_loops=len(all_target_loops),
        srs_loops=srs_loops,
        logo_abs_path=logo_abs,
    )
    _add_executive_dashboard(doc, kit, loops_by_fcd, included_fcds, len(relevant_pids))
    _add_general_and_process_sections(doc, kit, config, manual_data, included_fcds)

    doc.add_page_break()
    doc.add_heading("Loop Descriptions", level=1)

    for fcd_id in included_fcds:
        sub_cfg = config.subsystems.get(fcd_id)
        sub_title = sub_cfg.title if sub_cfg else fcd_id
        loops = loops_by_fcd.get(fcd_id, [])
        doc.add_heading(f"{fcd_id} – {sub_title} ({len(loops)} Loops)", level=2)
        for lp in loops:
            _render_loop_card(doc, kit, lp)

    doc.save(output_path)
    return output_path
