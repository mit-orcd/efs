#!/usr/bin/env python3
"""gate_ports.py TEST [ARGS]: run a cluster test or harness with its daemons on 18900 to 18999 only (EFS_EVIDENCE_PORTS=LOW-HIGH: another range).
EFS_EVIDENCE_REUSE=1: a port that only has TIME_WAIT connections is free too (efsd binds with SO_REUSEADDR), for a
narrow range used by back-to-back runs."""
import os, runpy, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
os.environ.setdefault('EFS_EVIDENCE_PORTS', '18900-18999')  # read by k33_daemons, here and in child drivers
sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).resolve().parent))
runpy.run_path(sys.argv[0], run_name='__main__')
