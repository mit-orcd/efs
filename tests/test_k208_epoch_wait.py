#!/usr/bin/env python3
"""K208: a STALE round whose captured epoch rose since the round before renews the REPORT's wait (D64), an unchanged
epoch, a call without a wait scope and a cancelled record do not. The production loop of write.c, over the real
progress.c with a stepped clock, as test_k122_report_loop.py runs it (its K208_ONLY cases). No daemon or mount."""
import os, subprocess, sys
from pathlib import Path
here = Path(__file__).resolve().parent
subprocess.run([sys.executable, str(here / 'test_k122_report_loop.py')], check=True, env=dict(os.environ, K208_ONLY='1'))
