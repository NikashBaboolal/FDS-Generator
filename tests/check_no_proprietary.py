"""Confidentiality & clean-repository audit script.

Verifies that zero proprietary company/client/OEM/project names or binary
engineering documents exist anywhere in the FDS-Generator repository.
"""

from __future__ import annotations

import os
import sys

BANNED_TERMS = [
    "mondi",
    "vuselela",
    "andritz",
    "sappi",
    "evaps",
    "powerfluid",
    "c-01-853926",
    "n285-19",
    "d285-r23200",
    "285-01-30",
    "gantner",
    "koravitsch",
    "richards bay",
    "8020-002-33",
]

BANNED_EXTENSIONS = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".dwg", ".dxf"}


def main() -> int:
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    violations: list[str] = []

    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", ".venv", "venv")]
        for fname in filenames:
            fpath = os.path.join(dirpath, fname)
            rel = os.path.relpath(fpath, repo_root)
            ext = os.path.splitext(fname)[1].lower()
            if ext in BANNED_EXTENSIONS:
                violations.append(f"Banned file type in repo: {rel}")
                continue
            # Skip self when checking banned strings
            if rel.replace("\\", "/") == "tests/check_no_proprietary.py":
                continue
            try:
                with open(fpath, "r", encoding="utf-8") as fh:
                    content = fh.read().lower()
            except UnicodeDecodeError:
                continue
            for term in BANNED_TERMS:
                if term in content:
                    violations.append(f"Banned term '{term}' found in {rel}")

    if violations:
        print("CONFIDENTIALITY AUDIT FAILED:")
        for v in violations:
            print(" -", v)
        return 1

    print("CONFIDENTIALITY AUDIT PASSED: 0 proprietary terms and 0 confidential files in repository.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
