"""End-to-end synthetic integration test verifying company-agnostic FDS generation."""

from __future__ import annotations

import os
import sys
import tempfile

import docx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fds_generator.config import ProjectConfig
from fds_generator.cross_reference import cross_reference_and_enrich
from fds_generator.ingest_manual import ingest_manual
from fds_generator.models import (
    ConsolidatedLoop,
    FCDSheetRaw,
    LoopArchetype,
    PIDSheet,
    RailSignal,
)
from fds_generator.render_docx import render_fds_document
from generate_fds import verify_master_docx


def _make_synthetic_loop(tag: str, desc: str, fbs: list[str], arch: LoopArchetype, io_in: str = "AI", pins: dict | None = None) -> ConsolidatedLoop:
    sh = FCDSheetRaw(
        fcd_id="FCD-001",
        filename="FCD-001_Water_and_Steam.pdf",
        pdf_page=5,
        draw_no="3001",
        page_str="5 / 20",
        unit_tag=tag,
        variable_type=arch.value,
        function_code=fbs[0] if fbs else "DCS",
        description=desc,
        is_srs=(arch == LoopArchetype.STATUS),
        rev_date="2026-01-15",
        hmi_ranges=["0...100 %" if arch in (LoopArchetype.HAND_CONTROL, LoopArchetype.VSD_MOTOR) else "0...500 °C"],
        hmi_alarms=["ALARM SE"] if arch == LoopArchetype.TRANSMITTER else [],
        function_blocks=fbs,
        pin_values=pins or {},
        inputs=[RailSignal(grid_row=5, y=248.5, tag=tag, signal_label="Input", mnemonic="SIG-IN", io_channel=io_in, ref_page="", ref_row="", ref_tag="", ref_draw_no="")],
        outputs=[RailSignal(grid_row=5, y=248.5, tag=tag, signal_label="Output", mnemonic="SIG-OUT", io_channel="AO" if arch == LoopArchetype.HAND_CONTROL else "DO", ref_page="10", ref_row="4", ref_tag="100-TC-1001", ref_draw_no="3001")],
        all_tags=[tag],
    )
    return ConsolidatedLoop(
        fcd_id="FCD-001",
        subsystem_title="Water and Steam System",
        draw_no="3001",
        unit_tag=tag,
        description=desc,
        variable_type=arch.value,
        function_code=fbs[0] if fbs else "DCS",
        is_srs=(arch == LoopArchetype.STATUS),
        archetype=arch,
        sheet_numbers=[5],
        total_fcd_pages=20,
        raw_sheets=[sh],
    )


def main() -> int:
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg_path = os.path.join(repo_root, "examples", "sample_project_config.yaml")
    config, _ = ProjectConfig.from_yaml(cfg_path)

    manual_data = ingest_manual("", config)
    pid_sheets = [
        PIDSheet(
            page_num=1,
            doc_no="100-01-0001",
            title="STEAM GENERATION SYSTEM",
            revision="Rev 0",
            date="2026-01-15",
            tags=["100-TT-1001", "100-TC-1001", "100-TV-1001", "100-XV-1002"],
            equip_tags=["100-101"],
            valve_hints={"100-TV-1001": "FC (Fail Closed)"},
        )
    ]
    pid_index = {t: pid_sheets for t in pid_sheets[0].tags + pid_sheets[0].equip_tags}

    loops = [
        _make_synthetic_loop("100-EY-1001", "HEAT DUTY CALCULATION", ["CALC"], LoopArchetype.CALCULATION),
        _make_synthetic_loop("100-TT-1001", "LIVE STEAM TEMPERATURE", ["AIND"], LoopArchetype.TRANSMITTER, pins={"MVHH": "490 °C", "MVH": "475 °C", "AHYS": "5 °C", "DELAY_HH": "5 s"}),
        _make_synthetic_loop("100-LS-1001", "DRUM LEVEL LOW SWITCH", ["DI"], LoopArchetype.SWITCH, io_in="DI"),
        _make_synthetic_loop("100-EE-1001", "BOILER TRIP STATUS", ["INTERL"], LoopArchetype.STATUS, io_in="SRS", pins={"IL_LL": "-200 mm", "DELAY_LL": "3 s"}),
        _make_synthetic_loop("100-TC-1001", "STEAM TEMPERATURE CONTROLLER", ["PID"], LoopArchetype.CONTROL_LOOP, pins={"CONDIR": "1", "SPL": "400 °C", "SPH": "480 °C", "FC_IN2": "100%"}),
        _make_synthetic_loop("100-TV-1001", "ATTEMPERATOR SPRAY VALVE", ["MANL"], LoopArchetype.HAND_CONTROL),
        _make_synthetic_loop("100-XV-1002", "STEAM ISOLATION VALVE", ["VALVE"], LoopArchetype.ON_OFF_VALVE, io_in="DI"),
        _make_synthetic_loop("100-102", "DOSING PUMP MOTOR", ["MOT1DIR"], LoopArchetype.DOL_MOTOR, io_in="MCC Bus"),
        _make_synthetic_loop("100-101", "FEEDWATER PUMP VSD", ["MOT1DIR", "MANL"], LoopArchetype.VSD_MOTOR, io_in="VSD Bus"),
        _make_synthetic_loop("100-SQ-1001", "STARTUP SEQUENCE", ["GC", "STEP"], LoopArchetype.SEQUENCE_GROUP, io_in="Logic"),
    ]

    fcd_results = {
        "FCD-001": {
            "fcd_id": "FCD-001",
            "filename": "FCD-001_Water_and_Steam.pdf",
            "total_pages": 20,
            "diagram_pages": 10,
            "loops": loops,
        }
    }

    enriched = cross_reference_and_enrich(
        fcd_results=fcd_results,
        pid_sheets=pid_sheets,
        pid_tag_index=pid_index,
        pid_valve_hints={"100-TV-1001": "FC (Fail Closed)"},
        manual_data=manual_data,
        config=config,
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        # 1. Create a synthetic company logo PNG and verify logo embedding in cover + header
        from PIL import Image
        logo_path = os.path.join(tmpdir, "acme_logo.png")
        Image.new("RGB", (240, 80), color=(15, 44, 89)).save(logo_path)
        config.branding.logo_path = logo_path

        out_docx = os.path.join(tmpdir, "Acme_Master_FDS.docx")
        render_fds_document(
            output_path=out_docx,
            config=config,
            doc_title="Functional Design Specification",
            subtitle=f"Master Plant FDS – {config.plant_area}",
            area_footer_label=config.area_short_label,
            manual_data=manual_data,
            pid_sheets=pid_sheets,
            fcd_results=fcd_results,
            loops_by_fcd=enriched,
            config_base_dir=tmpdir,
        )
        verify_master_docx(out_docx, config, expected_loops=len(loops))
        doc = docx.Document(out_docx)
        full_text = "\n".join(p.text for p in doc.paragraphs)
        assert "ACME PROCESS INDUSTRIES" in full_text
        assert "Unit 100" in full_text
        assert len(doc.inline_shapes) >= 1, "Expected cover page company logo inline shape"
        assert len(doc.sections[0].header.tables) >= 1, "Expected header logo table"
        body_xml = doc._body._body.xml
        assert "cantSplit" in body_xml, "Expected cantSplit on table rows"
        assert "tblHeader" in body_xml, "Expected tblHeader on table header rows"

        # 2. Verify company document guidelines (reference_docx) mode
        ref_doc = docx.Document()
        ref_doc.add_paragraph("PLACEHOLDER_TO_STRIP")
        ref_path = os.path.join(tmpdir, "company_guideline.docx")
        ref_doc.save(ref_path)
        config.branding.reference_docx = ref_path

        out_ref_docx = os.path.join(tmpdir, "Acme_Guideline_FDS.docx")
        render_fds_document(
            output_path=out_ref_docx,
            config=config,
            doc_title="Functional Design Specification",
            subtitle=f"Master Plant FDS – {config.plant_area}",
            area_footer_label=config.area_short_label,
            manual_data=manual_data,
            pid_sheets=pid_sheets,
            fcd_results=fcd_results,
            loops_by_fcd=enriched,
            config_base_dir=tmpdir,
        )
        verify_master_docx(out_ref_docx, config, expected_loops=len(loops))
        doc_ref = docx.Document(out_ref_docx)
        assert "PLACEHOLDER_TO_STRIP" not in "\n".join(p.text for p in doc_ref.paragraphs)
        print(f"SUCCESS: Verified synthetic company-branded FDS + logo + guideline mode ({len(loops)} archetypes, {len(doc.tables)} tables).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
