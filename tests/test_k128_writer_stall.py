#!/usr/bin/env python3
"""K128 writer stall, open: the reproducer (not wired, run by hand). The same run as tests/test_k128_utimens_writer.py
with the writer's fraction of its alone rate asserted (at least 0.02): it fails while the client pauses 50 ms << attempt
per BUSY answer of a REPORT against a standing utimens intent. See docs/status/2026-11/k128-utimens-writer-20261113.md."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_k128_utimens_writer as gate  # noqa: E402
sys.exit(gate.main(stall=True))
