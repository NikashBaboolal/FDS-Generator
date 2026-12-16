# Functional Design Specification (FDS) Generator — General Engineering & Ingestion Specification

**Applicable Standards**: ISA-5.1 / DIN 19227 Tagging, IEC 61131-3 / Comos FUP Function Blocks, Standard Industrial DCS / SIS / BMS FDS Format  

---

## 1. Purpose & Scope

This specification defines a **company-agnostic, configuration-driven methodology** to ingest three primary plant engineering inputs:
1. **Piping & Instrumentation Diagrams (P&IDs)** — physical process topology, equipment tags, instrument/valve tags, actuation type, fail modes, redundancy, and safety instrumentation boundaries.
2. **Control Loop Logic Diagrams / Functional Control Diagrams (FCDs / FUPs)** — vector logic sheets containing signal channels, HMI display ranges, function block logic (`AIND`, `INTERL`, `PID`, `MANL`, `MOT1DIR`, `MOT2DIR`, `VALVE`, `MOTVAL`, `SGC`, `GC`, `AS`, `CALC`, `FUNG`, `AVG2/3/5`, `SRS`), parameters, alarm/interlock limits & delays, force conditions (`FC1`/`FC2`), and cross-sheet dependencies.
3. **OEM Operation & Maintenance Manuals** — plant design basis, general process description, subsystem-by-subsystem equipment and instrumentation narratives, normal operating parameters, and closed-loop control philosophies.

Using a project-specific `project_config.yaml`, the generator outputs **company-specific, audit-ready Microsoft Word (`.docx`) Functional Design Specifications** tailored to the target client, site, plant area, and project number.

---

## 2. Output Document Architecture & Formatting Rules

Every generated FDS `.docx` document follows this standardized hierarchy:

### 2.1 Page Layout, Typography, Logo & Document Guidelines
- **Company Guidelines (`branding.reference_docx`)**: When a corporate `.docx` template/guideline file is specified, the renderer inherits its page geometry, margins, and base styles, stripping any placeholder body content before populating the FDS. Otherwise, it applies a clean, modern A4/Letter engineering layout (`Segoe UI` typography, deep navy `#0F2C59` headings, `#F4F7FA` label/zebra tint, `#D6DEE6` hairline gridlines, `cantSplit` rows, and `tblHeader` repeating headers).
- **Company Logo (`branding.logo_path`)**: When a PNG/JPG logo is supplied, it is embedded on the Cover Page and scaled into the left side of the running Header.
- **Header**: Optional Company Logo (left) + `<Company Name> – <Site Name> | <Plant Area>` (right).
- **Footer**: `Page <PAGE> of <NUMPAGES>` | `<Company Name> <Site Name> <Area Label> FDS Rev <Revision>`.

### 2.2 Front Matter & Main Sections
1. **Title Page**: Company Name, Site & Plant Area, Project Number, Document Title (`Functional Design Specification`), Subsystem Title (if applicable), Revision, and Issue Date.
2. **Document Control**:
   - **Metadata Table (6×2)**: `Author`, `File Name`, `Project / Area`, `Created`, `Last Edited` (Word `SAVEDATE` field), `Number of Pages` (Word `NUMPAGES` field).
   - **Revision History Table (4-column)**: `Version | Revision Date | Revision Description | Author(s)`.
3. **Table of Contents**: Native Word `TOC \o "1-3" \h \z \u` field.
4. **Heading 2: Abbreviations**: 2-column table (`Abbreviation | Description`) compiled from the OEM Manual and standard DCS/SIS terminology.
5. **Heading 2: References**: 3-column table listing the OEM Operation Manual, Function Block Standard, FCD Drawings, and P&ID Drawings.
6. **Heading 1: General Process Description**: Plant-level process overview and Design Basis table synthesized from the OEM Manual and `project_config.yaml`.
7. **Heading 1: Process Description, Equipment and Instrumentation**: `Heading 2` subsections per subsystem referencing plant equipment, instrumentation, P&IDs, and OEM Manual narratives.
8. **Heading 1: General Control Considerations**: Plant-wide DCS, CLC, and SIS/SRS conventions (sensor fault `SEA` handling, Modbus/fieldbus scaling, fail-safe NC switch wiring, redundant sensor voting, bumpless `MAN`/`AUTO`/`REM` transfer, `CONDIR` convention, motor/valve supervision timers, sequences, and SIS/BMS priority).
9. **Heading 1: Loop Descriptions**: Grouped by Subsystem (`Heading 2`) → Loop (`Heading 3: <Tag> – <Loop Description>`) → 2-column `Table Grid` specification table matching one of the **10 Loop Archetypes** (Section 5).

---

## 3. Source Ingestion Rules

### 3.1 Source 1 — P&IDs
1. **Title Block Indexing**: Extract Drawing No. (matching `tag_patterns.pid_doc_no_regex`), Sheet Title, Revision, and Date.
2. **Tag Extraction**: Match instrument/valve/controller tags (`tag_patterns.instrument_regex`) and equipment/drive tags (`tag_patterns.equipment_regex`).
3. **Valve Fail Mode & Actuation Inference**: Scan local text windows around valve tags for fail-safe annotations (`FC` Fail Closed, `FO` Fail Open, `FL` Fail Last / Stay-Put) and actuator type (Pneumatic, Solenoid, Electric Motorised `M`).

### 3.2 Source 2 — Vector Control Loop Logic Diagrams (FCDs / FUPs)
Vector FUP diagrams follow a configurable 2D coordinate grid (`parser_coords` in `project_config.yaml`):
1. **Page Classification**: Detect functional diagram sheets by header keyword (`"Functional diagram"`) or presence of `Unit:` title block + grid row markers (`1..26`).
2. **Spatial Zone Extraction**:
   - **Title Block**: `Unit` tag, `Draw. no.`, `Page`, `Variable Type`, `Function Code`, `SRS` safety badge, `Loop Description`, `Rev. Date`.
   - **Top HMI Field**: Engineering display range (`min...max unit`), HMI variables (`PV`, `SP`, `SPA`, `OUT`), and configured HMI alarm flags (`ALARM SE`, `ALARM DH/DL`, `WH`, `WL`, `AH`, `AL`, `AHH`, `ALL`).
   - **Left Input Rail**: Group stacked lines (Tag + Signal Label, Mnemonic, I/O Channel `AI`/`DI`/`MCC Bus`/`VSD Bus`/`SRS`, and upstream `<Page>/<Row> <SourceTag> Draw. no:<DrawNo>` cross-references).
   - **Center Logic Canvas**: Detect Function Blocks (`AIND`, `INTERL`, `PID`, `MANL`, `MOT1DIR`, `MOT2DIR`, `VALVE`, `MOTVAL`, `SGC`, `GC`, `AS`, `CALC`, `FUNG`, `AVG2/3/5`, `SQRT`, `PT1`, `LIMIT`, `RAMP`, `SEL`, logic gates) and bind numeric/time literals immediately left of known input pins (`MVHH..MVLL`, `IL_HH..IL_LL`, `RL_HH..RL_LL`, `AHYS`, `IL_HYST`, `DELAY_*`, `FILTER`, `SPH`, `SPL`, `OUTH`, `OUTL`, `SP RAMP`, `Y RAMP`, `FC_IN1`, `FC_IN2`, `CONDIR`, `Kp`, `Ti`, `Td`).
   - **Right Output Rail**: Physical outputs (`AO`, `DO`, `MCC Bus`, `VSD Bus`) and downstream cross-references.
3. **Multi-Sheet Loop Consolidation**: Group all diagram sheets within an FCD sharing the same `Unit` tag (e.g., VSD motor spanning Speed Setpoint + Motor + Interlocks + Current, or Sequence spanning Command + Steps `1..N`) into **one unified FDS Loop Table**.

### 3.3 Source 3 — OEM Operation Manual
1. Extract Abbreviations, General Overview, and Subsystem Narratives mapped to FCD subsystems via `subsystems.<fcd_id>.manual_chapters` in `project_config.yaml`.
2. Extract Closed-Loop Control narratives (e.g., Chapter 31) indexed by loop tag and heading to enrich `Control Loop` descriptions.

---

## 4. Loop Archetype Classification Priority

| Priority | Condition / Function Blocks Present | FDS Archetype |
|---|---|---|
| 1 | `MOT1DIR` / `MOT2DIR` **AND** (`VSD` bus or Speed `MANL`/AO) | **VSD Motor** |
| 2 | `MOT1DIR` / `MOT2DIR` (without VSD speed control) | **DOL Motor** |
| 3 | `PID` block | **Control Loop** |
| 4 | `VALVE` or `MOTVAL` block | **On-Off Valve** |
| 5 | `MANL` block (standalone modulating station) | **Hand Control** |
| 6 | `SGC`, `GC`, `AS`, `STEP`, or `-SGC-`/`-SQ-` tag | **Sequence / Subgroup Control** |
| 7 | `CALC`, `FUNG`, `AVG2/3/5`, `SQRT`, or `-EY-`/`-FY-`/`-PY-`/`-TY-`/`-LY-` | **Calculation** |
| 8 | `AIND`, `*IZLY`, or analog transmitter tag (`-TT-`, `-PT-`, `-FT-`, `-LT-`, etc.) | **Transmitter** |
| 9 | Binary field `DI` input with switch tag (`-LS-`, `-PS-`, `-TS-`, `-FS-`, `-ZS-`, etc.) | **Switch** |
| 10 | Computed boolean permissive, interlock, trip logic, or HMI status | **Status** |

---

## 5. Prescribed FDS Loop Table Schemas

1. **Calculation (6 rows)**: `Description | Inputs | Ranges | Related Controls | Limits & Alarms [nested 6-col: Limit, Value, Hysteresis, Alarm, Alarm Delay, Block] | Notes`
2. **Transmitter (6 rows)**: `Description | Inputs | Ranges | Related Controls | Limits & Alarms [nested 6-col] | Notes`
3. **Switch (6 rows)**: `Description | Inputs | States | Related Controls | States & Alarms [nested 4-col: State, Alarm, Alarm Delay, Block] | Notes`
4. **Status (6 rows)**: `Description | Inputs | States | Related Controls | Alarms [nested 4-col] | Notes`
5. **Control Loop (11 rows)**: `Description | Inputs | Ranges | Control | Interlocks | Related Controls | Control Parameters | Limits & Alarms [nested 6-col] | Valve Fail Mode | Outputs | Notes`
6. **Hand Control (10 rows)**: `Description | Inputs | Ranges | Control | Interlocks | Related Controls | Limits & Alarms [nested 6-col] | Valve Fail Mode | Outputs | Notes`
7. **On-Off Valve (9 rows)**: `Description | Inputs | Control | Interlocks | Related Controls | Limits & Alarms [nested 2-col: Limit, Alarm Delay] | Valve Fail Mode | Outputs | Notes`
8. **DOL Motor (9 rows)**: `Description | Inputs | Ranges | Control | Interlocks | Related Controls | Alarms | Outputs | Notes`
9. **VSD Motor (9 rows)**: `Description | Inputs | Ranges | Control | Interlocks | Related Controls | Alarms | Outputs | Notes`
10. **Sequence / Subgroup Control (9 rows)**: `Description | Inputs | States | Control | Interlocks | Related Controls | Alarms | Outputs | Notes`
