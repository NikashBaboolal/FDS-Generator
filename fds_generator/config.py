"""YAML-driven project configuration loader and template scaffolder."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

import yaml


DEFAULT_CONTROL_CONSIDERATIONS: List[Tuple[str, str]] = [
    (
        "Signal Health & Sensor Fault Detection (SEA)",
        "All analogue field signals (4–20 mA / HART / fieldbus) monitored via analog input blocks include hardware "
        "open-loop and out-of-range detection (SEA). Unless specified otherwise in an individual loop table, a sensor "
        "fault raises an HMI operator alarm and initiates configured bumpless hold, fallback value, or safe interlock action.",
    ),
    (
        "DCS–SIS/SRS Communication Scaling",
        "Analogue and status signals exchanged between the Basic Process Control System (BPCS/DCS) and Safety Related "
        "System (SIS/SRS/BMS) follow the project communication interface scaling specification.",
    ),
    (
        "Fail-Safe Field Switches",
        "Digital process switches (level, pressure, temperature, flow, position, emergency stop) are wired normally "
        "closed / energised in healthy service (1 = Normal / Healthy, 0 = Alarm / Tripped) so wire break or power loss "
        "asserts the safe alarm state.",
    ),
    (
        "Redundant Sensor Voting & Deviation Monitoring",
        "Critical process measurements employ redundant transmitters with AVG2 / AVG3 / AVG5 signal conditioning in the "
        "DCS and 1oo2 / 2oo3 voting in the SIS/SRS. Inter-transmitter spread exceeding DEV triggers a deviation alarm.",
    ),
    (
        "Controller Modes & Bumpless Transfer (PID / MANL)",
        "All PID and MANL blocks support bumpless mode transitions (MAN / AUTO / REM). While in MAN or forced (FC1/FC2), "
        "working setpoints track PV (or OUT tracks FC_IN) to prevent step bumps upon re-enabling AUTO or REM.",
    ),
    (
        "Controller Action Convention (CONDIR)",
        "Per standard FUP convention, CONDIR = 0 specifies Direct Acting (output increases as measurement PV increases) "
        "and CONDIR = 1 specifies Reverse Acting (output decreases as PV increases).",
    ),
    (
        "Motor & Valve Supervision Timers",
        "On-off valves (VALVE) and motorised valves (MOTVAL) monitor Open and Closed limit switches continuously; limit "
        "discrepancy beyond configured supervision timers raises a Position Error alarm. Motors (MOT1DIR / MOT2DIR) "
        "monitor MCC/VSD Ready, Run feedback, and Thermal/Drive fault; IL_ABS and IL_LIM interlocks inhibit starting and "
        "trip running drives.",
    ),
    (
        "Subgroup Controls (SGC), Duty Switchover (AS) & Sequences (GC / SQ)",
        "Subgroup and sequence blocks execute ordered start-up and shutdown transitions. Each step checks transition "
        "permissives against supervision timers; failure raises a step timeout alarm and holds or aborts safely.",
    ),
    (
        "Safety System Priority (SIS / SRS / BMS)",
        "High-integrity safety interlocks implemented in the Safety Related System hold unconditional priority over DCS "
        "BPCS controls and force final elements to their safe state.",
    ),
]


@dataclass
class TagPatternsConfig:
    instrument_regex: str = r"\b\d{2,4}-[A-Z]{1,6}\d?-\d{3,5}[A-Z0-9]*\b"
    equipment_regex: str = r"\b\d{2,4}-\d{3,4}[A-Z]?\b"
    pid_doc_no_regex: str = r"\b(\d{2,4}-\d{2}-\d{4})\b"
    fcd_file_glob: str = "*.pdf"
    fcd_id_regex: str = r"^([A-Za-z0-9\-]+?)(?:_|\.pdf)"
    legend_doc_nos: List[str] = field(default_factory=list)


@dataclass
class ParserCoordsConfig:
    title_y_min: float = 718.0
    hmi_y_min: float = 85.0
    hmi_y_max: float = 160.0
    rail_y_min: float = 160.0
    rail_y_max: float = 714.0
    left_rail_x_min: float = 20.0
    left_rail_x_max: float = 190.0
    left_io_x_min: float = 145.0
    right_rail_x_min: float = 940.0
    right_rail_x_max: float = 1096.0
    right_io_x_min: float = 1068.0
    grid_row1_y: float = 163.2
    grid_row_step: float = 21.3


@dataclass
class SubsystemConfig:
    title: str
    slug: str
    manual_chapters: List[int] = field(default_factory=list)


@dataclass
class ManualConfig:
    doc_no: str = "OEM-MANUAL-001"
    title: str = "Operation & Maintenance Manual"
    revision: str = "Rev 0"
    date: str = ""
    general_overview_intro: str = ""
    boilerplate_prefixes: List[str] = field(
        default_factory=lambda: ["Page ", "Revision", "Dok. Nr.", "All rights reserved"]
    )
    design_basis: List[Tuple[str, str]] = field(default_factory=list)


@dataclass
class BrandingConfig:
    logo_path: str = ""
    logo_width_cover_in: float = 2.1
    logo_width_header_in: float = 0.85
    reference_docx: str = ""
    font_family: str = "Segoe UI"
    primary_color: str = "0F2C59"
    secondary_color: str = "1E4E79"
    accent_color: str = "0D9488"
    srs_accent_color: str = "B91C1C"
    surface_tint: str = "F4F7FA"
    border_color: str = "D6DEE6"
    page_size: str = "A4"


@dataclass
class InputsConfig:
    pid_pdf: str = ""
    manual_pdf: str = ""
    logic_dir: str = ""
    output_dir: str = "Output_FDS"


@dataclass
class ProjectConfig:
    company_name: str
    site_name: str
    plant_area: str
    area_short_label: str
    project_no: str
    revision: str = "0"
    author: str = "Automated FDS Generator"
    document_standard: str = "ISA-5.1 / DIN 19227 / IEC 61131-3 FUP"
    function_block_ref_doc: str = "Function Block Standard Reference"
    srs_fcd_ids: List[str] = field(default_factory=list)
    pid_skip_words: List[str] = field(
        default_factory=lambda: [
            "PIPING", "INSTRUMENTATION", "DRAWING", "REVISION", "DATE", "PAGE",
            "SCALE", "CHECKED", "APPROVED", "DESIGNED", "CUSTOMER", "PROJECT",
            "CONTRACT", "SHEET", "OF", "N.T.S.", "SIZE", "A1", "A0",
        ]
    )
    inputs: InputsConfig = field(default_factory=InputsConfig)
    branding: BrandingConfig = field(default_factory=BrandingConfig)
    tag_patterns: TagPatternsConfig = field(default_factory=TagPatternsConfig)
    parser_coords: ParserCoordsConfig = field(default_factory=ParserCoordsConfig)
    manual_config: ManualConfig = field(default_factory=ManualConfig)
    subsystems: Dict[str, SubsystemConfig] = field(default_factory=dict)
    draw_no_to_fcd: Dict[str, str] = field(default_factory=dict)
    extra_abbreviations: Dict[str, str] = field(default_factory=dict)
    general_control_considerations: List[Tuple[str, str]] = field(
        default_factory=lambda: list(DEFAULT_CONTROL_CONSIDERATIONS)
    )

    def resolve_path(self, raw_path: str, base_dir: str) -> str:
        if not raw_path:
            return ""
        if os.path.isabs(raw_path):
            return raw_path
        return os.path.abspath(os.path.join(base_dir, raw_path))

    @classmethod
    def from_yaml(cls, yaml_path: str) -> Tuple["ProjectConfig", str]:
        with open(yaml_path, "r", encoding="utf-8") as fh:
            raw: Dict[str, Any] = yaml.safe_load(fh) or {}

        base_dir = os.path.dirname(os.path.abspath(yaml_path))

        inp_raw = raw.get("inputs", {})
        inputs = InputsConfig(
            pid_pdf=inp_raw.get("pid_pdf", ""),
            manual_pdf=inp_raw.get("manual_pdf", ""),
            logic_dir=inp_raw.get("logic_dir", ""),
            output_dir=inp_raw.get("output_dir", "Output_FDS"),
        )

        br_raw = raw.get("branding", {})
        branding = BrandingConfig(
            logo_path=br_raw.get("logo_path", ""),
            logo_width_cover_in=float(br_raw.get("logo_width_cover_in", 2.1)),
            logo_width_header_in=float(br_raw.get("logo_width_header_in", 0.85)),
            reference_docx=br_raw.get("reference_docx", ""),
            font_family=br_raw.get("font_family", "Segoe UI"),
            primary_color=str(br_raw.get("primary_color", "0F2C59")).lstrip("#"),
            secondary_color=str(br_raw.get("secondary_color", "1E4E79")).lstrip("#"),
            accent_color=str(br_raw.get("accent_color", "0D9488")).lstrip("#"),
            srs_accent_color=str(br_raw.get("srs_accent_color", "B91C1C")).lstrip("#"),
            surface_tint=str(br_raw.get("surface_tint", "F4F7FA")).lstrip("#"),
            border_color=str(br_raw.get("border_color", "D6DEE6")).lstrip("#"),
            page_size=str(br_raw.get("page_size", "A4")).upper(),
        )

        tp_raw = raw.get("tag_patterns", {})
        tag_patterns = TagPatternsConfig(
            instrument_regex=tp_raw.get("instrument_regex", TagPatternsConfig.instrument_regex),
            equipment_regex=tp_raw.get("equipment_regex", TagPatternsConfig.equipment_regex),
            pid_doc_no_regex=tp_raw.get("pid_doc_no_regex", TagPatternsConfig.pid_doc_no_regex),
            fcd_file_glob=tp_raw.get("fcd_file_glob", "*.pdf"),
            fcd_id_regex=tp_raw.get("fcd_id_regex", TagPatternsConfig.fcd_id_regex),
            legend_doc_nos=list(tp_raw.get("legend_doc_nos", [])),
        )

        pc_raw = raw.get("parser_coords", {})
        parser_coords = ParserCoordsConfig(**pc_raw) if pc_raw else ParserCoordsConfig()

        mc_raw = raw.get("manual_config", {})
        design_basis = [(str(k), str(v)) for k, v in mc_raw.get("design_basis", [])]
        manual_config = ManualConfig(
            doc_no=mc_raw.get("doc_no", ManualConfig.doc_no),
            title=mc_raw.get("title", ManualConfig.title),
            revision=mc_raw.get("revision", ManualConfig.revision),
            date=mc_raw.get("date", ""),
            general_overview_intro=mc_raw.get("general_overview_intro", ""),
            boilerplate_prefixes=list(
                mc_raw.get("boilerplate_prefixes", ["Page ", "Revision", "Dok. Nr.", "All rights reserved"])
            ),
            design_basis=design_basis,
        )

        subsystems: Dict[str, SubsystemConfig] = {}
        for fcd_id, sdata in (raw.get("subsystems") or {}).items():
            subsystems[str(fcd_id)] = SubsystemConfig(
                title=sdata.get("title", str(fcd_id)),
                slug=sdata.get("slug", str(fcd_id).replace(" ", "_")),
                manual_chapters=[int(c) for c in sdata.get("manual_chapters", [])],
            )

        gcc_raw = raw.get("general_control_considerations")
        gcc = (
            [(str(item[0]), str(item[1])) for item in gcc_raw]
            if gcc_raw
            else list(DEFAULT_CONTROL_CONSIDERATIONS)
        )

        cfg = cls(
            company_name=raw.get("company_name", "Client Company"),
            site_name=raw.get("site_name", "Main Site"),
            plant_area=raw.get("plant_area", "Process Unit"),
            area_short_label=raw.get("area_short_label", raw.get("plant_area", "Plant")),
            project_no=raw.get("project_no", "PRJ-001"),
            revision=str(raw.get("revision", "0")),
            author=raw.get("author", "Automated FDS Generator"),
            document_standard=raw.get("document_standard", "ISA-5.1 / DIN 19227 / IEC 61131-3 FUP"),
            function_block_ref_doc=raw.get("function_block_ref_doc", "Function Block Standard Reference"),
            srs_fcd_ids=list(raw.get("srs_fcd_ids", [])),
            pid_skip_words=list(raw.get("pid_skip_words", ProjectConfig.pid_skip_words if hasattr(ProjectConfig, "pid_skip_words") else [])),
            inputs=inputs,
            branding=branding,
            tag_patterns=tag_patterns,
            parser_coords=parser_coords,
            manual_config=manual_config,
            subsystems=subsystems,
            draw_no_to_fcd={str(k): str(v) for k, v in (raw.get("draw_no_to_fcd") or {}).items()},
            extra_abbreviations={str(k): str(v) for k, v in (raw.get("extra_abbreviations") or {}).items()},
            general_control_considerations=gcc,
        )
        return cfg, base_dir


SAMPLE_YAML_TEMPLATE = """# Project FDS Generator Configuration
company_name: "Your Company Name"
site_name: "Site / Mill Name"
plant_area: "Unit 100 – Process Area"
area_short_label: "Unit 100"
project_no: "PRJ-0001"
revision: "0"
author: "Control Systems Engineering"
document_standard: "ISA-5.1 / DIN 19227 / IEC 61131-3 FUP"
function_block_ref_doc: "Function Block Description Standard"

inputs:
  pid_pdf: "inputs/PIDs.pdf"
  manual_pdf: "inputs/OEM_Manual.pdf"
  logic_dir: "inputs/Logic_Diagrams"
  output_dir: "Output_FDS"

branding:
  logo_path: ""                  # Optional: path to company logo (.png/.jpg)
  logo_width_cover_in: 2.1
  logo_width_header_in: 0.85
  reference_docx: ""             # Optional: path to company Word template/guidelines (.docx)
  font_family: "Segoe UI"
  primary_color: "0F2C59"
  secondary_color: "1E4E79"
  accent_color: "0D9488"
  srs_accent_color: "B91C1C"
  surface_tint: "F4F7FA"
  border_color: "D6DEE6"
  page_size: "A4"                # A4 or LETTER

tag_patterns:
  instrument_regex: "\\\\b\\\\d{2,4}-[A-Z]{1,6}\\\\d?-\\\\d{3,5}[A-Z0-9]*\\\\b"
  equipment_regex: "\\\\b\\\\d{2,4}-\\\\d{3,4}[A-Z]?\\\\b"
  pid_doc_no_regex: "\\\\b(\\\\d{2,4}-\\\\d{2}-\\\\d{4})\\\\b"
  fcd_file_glob: "*.pdf"
  fcd_id_regex: "^([A-Za-z0-9\\\\-]+?)(?:_|\\\\.pdf)"
  legend_doc_nos: []

srs_fcd_ids: []

manual_config:
  doc_no: "DOC-001"
  title: "Operation & Maintenance Manual"
  revision: "Rev 0"
  date: "2026-01-01"
  general_overview_intro: "Provide a concise overview of your plant process and control architecture here."
  design_basis:
    - ["Plant / Unit", "Unit 100 – Process Plant"]
    - ["Control System", "DCS (BPCS) + Safety Related System (SIS / BMS)"]

subsystems:
  FCD-001:
    title: "Water and Steam System"
    slug: "Water_and_Steam"
    manual_chapters: [4, 5]

draw_no_to_fcd: {}
extra_abbreviations: {}
"""


def write_sample_config(out_path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(SAMPLE_YAML_TEMPLATE)
    return out_path
