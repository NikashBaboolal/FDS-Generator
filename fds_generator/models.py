"""Generic data models, FDS archetype schemas, and IEC/DIN function block constants."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Tuple


class LoopArchetype(str, Enum):
    CALCULATION = "Calculation"
    TRANSMITTER = "Transmitter"
    SWITCH = "Switch"
    STATUS = "Status"
    CONTROL_LOOP = "Control Loop"
    HAND_CONTROL = "Hand Control"
    ON_OFF_VALVE = "On-Off Valve"
    DOL_MOTOR = "DOL Motor"
    VSD_MOTOR = "VSD Motor"
    SEQUENCE_GROUP = "Sequence / Subgroup Control"


ARCHETYPE_ROWS: Dict[LoopArchetype, List[str]] = {
    LoopArchetype.CALCULATION: [
        "Description",
        "Inputs",
        "Ranges",
        "Related Controls",
        "Limits & Alarms",
        "Notes",
    ],
    LoopArchetype.TRANSMITTER: [
        "Description",
        "Inputs",
        "Ranges",
        "Related Controls",
        "Limits & Alarms",
        "Notes",
    ],
    LoopArchetype.SWITCH: [
        "Description",
        "Inputs",
        "States",
        "Related Controls",
        "States & Alarms",
        "Notes",
    ],
    LoopArchetype.STATUS: [
        "Description",
        "Inputs",
        "States",
        "Related Controls",
        "Alarms",
        "Notes",
    ],
    LoopArchetype.CONTROL_LOOP: [
        "Description",
        "Inputs",
        "Ranges",
        "Control",
        "Interlocks",
        "Related Controls",
        "Control Parameters",
        "Limits & Alarms",
        "Valve Fail Mode",
        "Outputs",
        "Notes",
    ],
    LoopArchetype.HAND_CONTROL: [
        "Description",
        "Inputs",
        "Ranges",
        "Control",
        "Interlocks",
        "Related Controls",
        "Limits & Alarms",
        "Valve Fail Mode",
        "Outputs",
        "Notes",
    ],
    LoopArchetype.ON_OFF_VALVE: [
        "Description",
        "Inputs",
        "Control",
        "Interlocks",
        "Related Controls",
        "Limits & Alarms",
        "Valve Fail Mode",
        "Outputs",
        "Notes",
    ],
    LoopArchetype.DOL_MOTOR: [
        "Description",
        "Inputs",
        "Ranges",
        "Control",
        "Interlocks",
        "Related Controls",
        "Alarms",
        "Outputs",
        "Notes",
    ],
    LoopArchetype.VSD_MOTOR: [
        "Description",
        "Inputs",
        "Ranges",
        "Control",
        "Interlocks",
        "Related Controls",
        "Alarms",
        "Outputs",
        "Notes",
    ],
    LoopArchetype.SEQUENCE_GROUP: [
        "Description",
        "Inputs",
        "States",
        "Control",
        "Interlocks",
        "Related Controls",
        "Alarms",
        "Outputs",
        "Notes",
    ],
}


KNOWN_FUNCTION_BLOCKS = {
    "AIND",
    "INTERL",
    "MANL",
    "MOT1DIR",
    "MOT2DIR",
    "PID",
    "VALVE",
    "MOTVAL",
    "SGC",
    "AS",
    "GC",
    "STEP",
    "FUNG",
    "CALC",
    "AVG2",
    "AVG3",
    "AVG5",
    "SQRT",
    "LIMIT",
    "RAMP",
    "PT1",
    "TIMER",
    "COUNT",
    "SEL",
    "COMP",
    "LIZLY",
    "PIZLY",
    "TIZLY",
    "FIZLY",
    "QIZLY",
}


@dataclass
class PIDSheet:
    page_num: int
    doc_no: str
    title: str
    revision: str
    date: str
    tags: List[str] = field(default_factory=list)
    equip_tags: List[str] = field(default_factory=list)
    valve_hints: Dict[str, str] = field(default_factory=dict)


@dataclass
class RailSignal:
    grid_row: int
    y: float
    tag: str
    signal_label: str
    mnemonic: str
    io_channel: str
    ref_page: str
    ref_row: str
    ref_tag: str
    ref_draw_no: str
    raw_lines: List[str] = field(default_factory=list)

    def format_text(self) -> str:
        parts = []
        if self.tag and self.signal_label:
            parts.append(f"{self.tag} ({self.signal_label})")
        elif self.tag:
            parts.append(self.tag)
        elif self.signal_label:
            parts.append(self.signal_label)
        if self.mnemonic:
            parts.append(f"[{self.mnemonic}]")
        if self.io_channel:
            parts.append(f"via {self.io_channel}")
        if self.ref_tag and self.ref_draw_no:
            parts.append(f"(Ref: {self.ref_tag}, Draw. {self.ref_draw_no} Sh. {self.ref_page}/{self.ref_row})")
        elif self.ref_draw_no:
            parts.append(f"(Ref: Draw. {self.ref_draw_no} Sh. {self.ref_page}/{self.ref_row})")
        return " ".join(parts) if parts else " ".join(self.raw_lines)


@dataclass
class FCDSheetRaw:
    fcd_id: str
    filename: str
    pdf_page: int
    draw_no: str
    page_str: str
    unit_tag: str
    variable_type: str
    function_code: str
    description: str
    is_srs: bool
    rev_date: str
    hmi_ranges: List[str] = field(default_factory=list)
    hmi_alarms: List[str] = field(default_factory=list)
    hmi_vars: List[str] = field(default_factory=list)
    function_blocks: List[str] = field(default_factory=list)
    pin_values: Dict[str, str] = field(default_factory=dict)
    fung_curves: List[List[Tuple[str, str]]] = field(default_factory=list)
    calc_notes: List[str] = field(default_factory=list)
    logic_notes: List[str] = field(default_factory=list)
    inputs: List[RailSignal] = field(default_factory=list)
    outputs: List[RailSignal] = field(default_factory=list)
    step_labels: List[str] = field(default_factory=list)
    all_tags: List[str] = field(default_factory=list)


@dataclass
class AlarmLimitRow:
    limit: str
    value: str
    hysteresis: str
    alarm: str
    delay: str
    block: str


@dataclass
class StateAlarmRow:
    state: str
    alarm: str
    delay: str
    block: str


@dataclass
class ConsolidatedLoop:
    fcd_id: str
    subsystem_title: str
    draw_no: str
    unit_tag: str
    description: str
    variable_type: str
    function_code: str
    is_srs: bool
    archetype: LoopArchetype
    sheet_numbers: List[int] = field(default_factory=list)
    total_fcd_pages: int = 0
    pid_refs: List[str] = field(default_factory=list)
    manual_narrative: str = ""
    raw_sheets: List[FCDSheetRaw] = field(default_factory=list)
    rows: Dict[str, str] = field(default_factory=dict)
    limits_alarms: List[AlarmLimitRow] = field(default_factory=list)
    state_alarms: List[StateAlarmRow] = field(default_factory=list)
    valve_delays: List[Tuple[str, str]] = field(default_factory=list)
    split_range_rows: List[Tuple[str, str, str]] = field(default_factory=list)
    sequence_steps: List[Tuple[str, str, str, str, str]] = field(default_factory=list)
