"""Config-driven CLI Entrypoint & Verifier for Functional Design Specification (FDS) Generator."""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
from collections import Counter
from typing import Dict, List

import docx

from fds_generator.config import ProjectConfig, write_sample_config
from fds_generator.cross_reference import cross_reference_and_enrich
from fds_generator.ingest_fcds import ingest_all_fcds
from fds_generator.ingest_manual import ingest_manual
from fds_generator.ingest_pids import ingest_pids
from fds_generator.models import ARCHETYPE_ROWS, ConsolidatedLoop
from fds_generator.render_docx import render_fds_document


def _safe_slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9\-_]+", "_", text).strip("_")


def _write_loop_index_csv(csv_path: str, loops_by_fcd: Dict[str, List[ConsolidatedLoop]]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow([
            "FCD ID",
            "Subsystem",
            "Draw. No.",
            "Unit Tag",
            "Loop Description",
            "Archetype",
            "Function Code",
            "SRS / SIS",
            "Sheet Count",
            "Source Sheets",
            "P&ID References",
            "OEM Manual Matched",
            "Limits/Alarms Count",
        ])
        for fcd_id, loops in sorted(loops_by_fcd.items()):
            for lp in loops:
                w.writerow([
                    fcd_id,
                    lp.subsystem_title,
                    lp.draw_no,
                    lp.unit_tag,
                    lp.description,
                    lp.archetype.value,
                    lp.function_code,
                    "Yes" if lp.is_srs else "No",
                    len(lp.sheet_numbers),
                    ",".join(str(s) for s in lp.sheet_numbers),
                    ", ".join(lp.pid_refs),
                    "Yes" if lp.manual_narrative else "No",
                    len(lp.limits_alarms) + len(lp.state_alarms) + len(lp.valve_delays),
                ])


def _write_summary_md(
    md_path: str,
    config: ProjectConfig,
    fcd_results: Dict[str, dict],
    loops_by_fcd: Dict[str, List[ConsolidatedLoop]],
    pid_count: int,
    master_path: str,
    subsystem_paths: List[str],
    elapsed_s: float,
) -> None:
    total_pdf_pages = sum(v["total_pages"] for v in fcd_results.values())
    total_diag_pages = sum(v["diagram_pages"] for v in fcd_results.values())
    total_loops = sum(len(v) for v in loops_by_fcd.values())
    arch_counts = Counter(lp.archetype.value for lps in loops_by_fcd.values() for lp in lps)
    srs_count = sum(1 for lps in loops_by_fcd.values() for lp in lps if lp.is_srs)

    lines = [
        f"# {config.company_name} – {config.site_name} ({config.plant_area}) FDS Generation Summary",
        "",
        f"- **Master FDS Output**: `{os.path.basename(master_path)}`",
        f"- **Subsystem FDS Files Generated**: `{len(subsystem_paths)}`",
        f"- **P&IDs Ingested**: `{pid_count}` sheets",
        f"- **FCDs Ingested**: `{len(fcd_results)}` files (`{total_diag_pages}` diagram pages across `{total_pdf_pages}` PDF pages)",
        f"- **Consolidated Unique Loops Documented**: `{total_loops}` (`{srs_count}` SRS / SIS loops)",
        f"- **Total Generation Time**: `{elapsed_s:.1f} s`",
        "",
        "## Loop Archetype Breakdown",
        "| Archetype | Loop Count |",
        "|---|---:|",
    ]
    for k, v in sorted(arch_counts.items(), key=lambda x: (-x[1], x[0])):
        lines.append(f"| {k} | {v} |")

    lines.extend([
        "",
        "## Subsystem Breakdown",
        "| FCD ID | Subsystem Area | PDF Pages | Diagram Sheets | Consolidated Loops | Output Subsystem FDS |",
        "|---|---|---:|---:|---:|---|",
    ])
    for fcd_id in sorted(fcd_results.keys()):
        fd = fcd_results[fcd_id]
        lps = loops_by_fcd.get(fcd_id, [])
        sub_cfg = config.subsystems.get(fcd_id)
        sub_title = sub_cfg.title if sub_cfg else fcd_id
        slug = sub_cfg.slug if sub_cfg else _safe_slug(fcd_id)
        out_name = f"{fcd_id}_{slug}_FDS_Rev{config.revision}.docx"
        lines.append(
            f"| {fcd_id} | {sub_title} | {fd['total_pages']} | {fd['diagram_pages']} | {len(lps)} | `Subsystems/{out_name}` |"
        )

    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def verify_master_docx(master_path: str, config: ProjectConfig, expected_loops: int | None = None) -> bool:
    assert os.path.exists(master_path), f"Missing Master FDS: {master_path}"
    doc = docx.Document(master_path)

    footer_text = " ".join(p.text for p in doc.sections[0].footer.paragraphs)
    assert config.company_name in footer_text, f"Company name missing in footer: {footer_text!r}"
    assert f"FDS Rev {config.revision}" in footer_text, f"Revision missing in footer: {footer_text!r}"
    footer_xml = doc.sections[0].footer._element.xml
    assert "PAGE" in footer_xml and "NUMPAGES" in footer_xml, "Missing PAGE/NUMPAGES XML fields"

    all_para_text = "\n".join(p.text for p in doc.paragraphs)
    for bad in ("<Mill>", "<Area>", "FDS Rev <x>", "TBD", "TODO"):
        assert bad not in all_para_text, f"Unresolved placeholder found: {bad}"

    h1s = [p.text for p in doc.paragraphs if p.style.name == "Heading 1"]
    h3s = [p.text for p in doc.paragraphs if p.style.name == "Heading 3"]
    for req_h1 in (
        "General Process Description",
        "Process Description, Equipment and Instrumentation",
        "General Control Considerations",
        "Loop Descriptions",
    ):
        assert req_h1 in h1s, f"Missing required Heading 1: {req_h1}"

    if expected_loops is not None:
        assert len(h3s) == expected_loops, f"Expected {expected_loops} H3 loops, got {len(h3s)}"

    valid_row_sets = {tuple(rows) for rows in ARCHETYPE_ROWS.values()}
    loop_table_matches = 0
    for tbl in doc.tables:
        if len(tbl.columns) == 2 and len(tbl.rows) in (6, 9, 10, 11):
            c0 = tuple(r.cells[0].text.strip() for r in tbl.rows)
            if c0 in valid_row_sets:
                loop_table_matches += 1
    assert loop_table_matches == len(h3s), f"H3 count ({len(h3s)}) != valid prescribed tables ({loop_table_matches})"
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Company-Agnostic Functional Design Specification (FDS) Generator.")
    parser.add_argument("--config", default="", help="Path to project_config.yaml")
    parser.add_argument("--init-config", default="", help="Write a blank sample project_config.yaml and exit")
    parser.add_argument("--subsystem", default="", help="Generate only matching FCD ID")
    parser.add_argument("--master-only", action="store_true", help="Generate only Master consolidated FDS")
    parser.add_argument("--verify", action="store_true", help="Run verification assertions after generation")
    args = parser.parse_args()

    if args.init_config:
        out = write_sample_config(args.init_config)
        print(f"Created sample configuration: {out}")
        return 0

    if not args.config:
        parser.error("--config <path/to/project_config.yaml> is required (or use --init-config <out.yaml>).")

    config, cfg_base = ProjectConfig.from_yaml(args.config)
    pid_pdf = config.resolve_path(config.inputs.pid_pdf, cfg_base)
    manual_pdf = config.resolve_path(config.inputs.manual_pdf, cfg_base)
    logic_dir = config.resolve_path(config.inputs.logic_dir, cfg_base)
    out_dir = config.resolve_path(config.inputs.output_dir, cfg_base)
    cache_dir = os.path.join(out_dir, "cache")

    t0 = time.perf_counter()
    print(f"[1/5] Ingesting P&IDs for {config.company_name} ({config.site_name})...")
    pid_sheets, pid_tag_index, pid_valve_hints = ingest_pids(pid_pdf, config, cache_dir=cache_dir)
    print(f"      Parsed {len(pid_sheets)} P&ID sheets, indexed {len(pid_tag_index)} unique tags.")

    print("[2/5] Ingesting OEM Operation Manual...")
    manual_data = ingest_manual(manual_pdf, config, cache_dir=cache_dir)
    print(f"      Extracted {len(manual_data.abbreviations)} abbreviations, {len(manual_data.chapter_narratives)} system chapters.")

    print("[3/5] Ingesting Control Loop Logic Diagrams (FCDs)...")
    only_fcd = args.subsystem.strip() or None
    fcd_results = ingest_all_fcds(logic_dir, config, only_fcd=only_fcd, cache_dir=cache_dir)
    total_loops = sum(len(v["loops"]) for v in fcd_results.values())
    print(f"      Parsed {len(fcd_results)} FCDs -> {total_loops} consolidated loops.")

    print("[4/5] Cross-referencing P&IDs, FCDs & OEM Manual...")
    loops_by_fcd = cross_reference_and_enrich(
        fcd_results=fcd_results,
        pid_sheets=pid_sheets,
        pid_tag_index=pid_tag_index,
        pid_valve_hints=pid_valve_hints,
        manual_data=manual_data,
        config=config,
    )

    print("[5/5] Rendering Word (.docx) FDS deliverables...")
    sub_paths: List[str] = []
    if not args.master_only:
        sub_dir = os.path.join(out_dir, "Subsystems")
        for fcd_id in sorted(loops_by_fcd.keys()):
            sub_cfg = config.subsystems.get(fcd_id)
            sub_title = sub_cfg.title if sub_cfg else fcd_id
            slug = sub_cfg.slug if sub_cfg else _safe_slug(fcd_id)
            sub_out = os.path.join(sub_dir, f"{fcd_id}_{slug}_FDS_Rev{config.revision}.docx")
            render_fds_document(
                output_path=sub_out,
                config=config,
                doc_title="Functional Design Specification",
                subtitle=f"Area: {fcd_id} – {sub_title}\n{config.plant_area}",
                area_footer_label=f"{config.area_short_label} ({fcd_id})",
                manual_data=manual_data,
                pid_sheets=pid_sheets,
                fcd_results=fcd_results,
                loops_by_fcd=loops_by_fcd,
                target_fcds=[fcd_id],
                config_base_dir=cfg_base,
            )
            sub_paths.append(sub_out)

    company_slug = _safe_slug(config.company_name)
    site_slug = _safe_slug(config.site_name)
    master_path = ""
    if not only_fcd:
        master_path = os.path.join(out_dir, f"{company_slug}_{site_slug}_Master_FDS_Rev{config.revision}.docx")
        render_fds_document(
            output_path=master_path,
            config=config,
            doc_title="Functional Design Specification",
            subtitle=f"Master Plant FDS – {config.plant_area}",
            area_footer_label=config.area_short_label,
            manual_data=manual_data,
            pid_sheets=pid_sheets,
            fcd_results=fcd_results,
            loops_by_fcd=loops_by_fcd,
            target_fcds=None,
            config_base_dir=cfg_base,
        )

    _write_loop_index_csv(os.path.join(out_dir, f"{company_slug}_{site_slug}_Loop_Index.csv"), loops_by_fcd)
    elapsed = time.perf_counter() - t0
    if not only_fcd:
        _write_summary_md(
            os.path.join(out_dir, f"{company_slug}_{site_slug}_FDS_Validation_Summary.md"),
            config,
            fcd_results,
            loops_by_fcd,
            len(pid_sheets),
            master_path,
            sub_paths,
            elapsed,
        )

    print(f"Done in {elapsed:.1f}s.")
    if args.verify and master_path:
        verify_master_docx(master_path, config, expected_loops=total_loops)
        print("[VERIFY] ALL CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
