# FDS Generator

A **company-agnostic, configuration-driven Functional Design Specification (FDS) Generator** for industrial process plants.

It ingests **Piping & Instrumentation Diagrams (P&IDs)**, **vector Control Loop Logic Diagrams (FCDs / FUPs)**, and **OEM Operation Manuals** and generates **company-branded, audit-ready Microsoft Word (`.docx`) Functional Design Specifications** alongside a complete CSV Loop Traceability Matrix and Markdown Validation Summary.

---

## Key Capabilities

- **100% Company- & Project-Agnostic**: All client branding, company logo (`branding.logo_path`), optional corporate Word template/guidelines (`branding.reference_docx`), color palette, site/plant names, tag regex conventions (ISA-5.1, DIN 19227, KKS, or custom), subsystem mappings, coordinate zones, and design-basis tables live in a single `project_config.yaml`.
- **Multi-Source Ingestion**:
  - **P&IDs**: Extracts drawing numbers, sheet titles, instrument/equipment tags, and actuator fail-mode annotations (`FC` / `FO` / `FL` / Motorised).
  - **Vector Control Logic Diagrams (FCDs / FUPs)**: Coordinate-aware 2D grid parser extracting Title Blocks, HMI display ranges/alarms, Left Input Rails, Center Function Blocks (`AIND`, `INTERL`, `PID`, `MANL`, `MOT1DIR`, `MOT2DIR`, `VALVE`, `MOTVAL`, `SGC`, `GC`, `AS`, `CALC`, `FUNG`, `AVG2/3/5`), bound pin parameters (`MVHH..LL`, `IL_HH..LL`, `RL_HH..LL`, `CONDIR`, `FC_IN1/2`, `DELAY_*`), and Right Output Rails.
  - **OEM Manuals**: Extracts abbreviations, general process descriptions, subsystem process/equipment narratives, and closed-loop control narratives.
- **Multi-Sheet Loop Consolidation**: Automatically merges multi-page loops (e.g., VSD motors spanning Speed Setpoint + Motor + Interlocks + Current sheets, or step sequences spanning Command + Step sheets) into one unified specification table.
- **10 Prescribed FDS Loop Archetypes**: `Calculation`, `Transmitter`, `Switch`, `Status`, `Control Loop`, `Hand Control`, `On-Off Valve`, `DOL Motor`, `VSD Motor`, and `Sequence / Subgroup Control`.
- **Company-Specific Output**: Generates both a **Master Consolidated FDS** and **individual Subsystem FDS `.docx` files** branded dynamically for the target company, site, and project.

---

## Quick Start

### 1. Install Dependencies
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Create Your Company / Project Configuration
Scaffold a blank configuration file for your project (or copy `examples/sample_project_config.yaml`):
```bash
python generate_fds.py --init-config my_project_config.yaml
```
Edit `my_project_config.yaml` with your company name, site/plant name, tag regexes, input file paths, and subsystem definitions.

### 3. Generate FDS Deliverables
```bash
# Generate Master FDS + all Subsystem FDSs + Loop Index CSV + Validation Summary
python generate_fds.py --config my_project_config.yaml --verify

# Generate a single subsystem FDS
python generate_fds.py --config my_project_config.yaml --subsystem FCD-001
```

---

## Repository Structure

```text
FDS-Generator/
├── generate_fds.py                  # CLI entrypoint & automated verifier
├── FDS_GENERATOR_INSTRUCTIONS.md    # Engineering & ingestion specification
├── requirements.txt
├── fds_generator/
│   ├── config.py                    # YAML ProjectConfig loader & template scaffolder
│   ├── models.py                    # Generic loop archetypes & data models
│   ├── ingest_pids.py               # Config-driven P&ID parser
│   ├── ingest_manual.py             # Config-driven OEM manual parser
│   ├── ingest_fcds.py               # Coordinate-aware FCD parser & consolidator
│   ├── cross_reference.py           # Multi-source cross-referencing & synthesis
│   └── render_docx.py               # Fast oxml-styled Word (.docx) renderer
├── examples/
│   └── sample_project_config.yaml   # Synthetic example configuration
└── tests/
    ├── test_generic_pipeline.py     # End-to-end synthetic FDS generation test
    └── check_no_proprietary.py      # Confidentiality & clean-repo audit
```

---

## Running Tests

```bash
python tests/check_no_proprietary.py
python tests/test_generic_pipeline.py
```

---

## Confidentiality & Engineering Disclaimer

- `.gitignore` excludes all `.pdf`, `.docx`, `.xlsx`, `.csv`, `inputs/`, `Output_FDS/`, and `cache/` directories so proprietary engineering drawings are never committed to version control.
- Generated FDS documents are **Revision 0 engineering drafts** and must be reviewed and approved by a qualified control/process engineer prior to commissioning, particularly for Safety-Related Systems (SRS / SIS / BMS).
