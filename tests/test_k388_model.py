#!/usr/bin/env python3
"""K388: the byte-range write turn, checked exhaustively (scripts/evidence/k388/model.py, calls of 1 and 2 requests,
writes at offsets 0, 1 and 3 of a two-cell file).

The rule must give a serial result and no deadlock in every interleaving; the controls (no open-ended append range,
requests of a call arriving in any order, and that without the drop) must not, or the checker checks nothing.
"""
import os, subprocess, sys
from pathlib import Path

model = Path(__file__).resolve().parent.parent / 'scripts/evidence/k388/model.py'
sys.exit(subprocess.run([sys.executable, str(model)], env=dict(os.environ, K388_MAXN='2', K388_OFFS='0,1,3', K388_DEEP='')).returncode)
