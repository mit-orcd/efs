#!/usr/bin/env python3
"""Verify N1's historical index retains every original byte except link rebasing."""
from pathlib import Path
import os
import re
import subprocess

ROOT = Path(__file__).resolve().parents[3]
SOURCE = "d7529ac5aac908da18fec46b11508f4c4463978d"
INDEX = ROOT / "docs/status/README.md"
ARCHIVE = ROOT / "docs/status/2026-11/ledger/20261129-007-status-index-checkpoint.md"
LINK = re.compile(r"\]\(([^)]+)\)")


def main():
    original = subprocess.check_output(
        ["git", "show", f"{SOURCE}:docs/status/README.md"], cwd=ROOT, text=True)
    archived = ARCHIVE.read_text()
    body = archived[archived.index("# Project status — work queue and evidence"):]

    def restore(match):
        target = match[1]
        if ":" in target or target.startswith("#"):
            return match[0]
        path, separator, anchor = target.partition("#")
        return "](" + os.path.relpath((ARCHIVE.parent / path).resolve(), INDEX.parent) + separator + anchor + ")"

    restored = LINK.sub(restore, body)
    if restored != original:
        raise SystemExit("FAIL: archived status checkpoint differs beyond link rebasing")
    subprocess.run(["git", "merge-base", "--is-ancestor", "acc5047f0", SOURCE], cwd=ROOT, check=True)
    print(f"PASS: {len(original.splitlines())} original lines and {len(LINK.findall(original))} link occurrences preserved; all non-link bytes identical; K174 fix is merged in source {SOURCE}")


if __name__ == "__main__":
    main()
