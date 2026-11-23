#!/usr/bin/env python3
"""Read-only P3-K source preflight: reads two source files and runs `git rev-parse` only; needs a git checkout."""
import json
from pathlib import Path
import subprocess
root = Path(__file__).resolve().parents[3]
store = (root / 'src/server/store.c').read_text()
common = (root / 'src/common/common.c').read_text()
removed = '"EFS_PUT_SYNC_MS", "A8)' in common
fixed = 'put_sync_window_ms = 200' in store
print(json.dumps({'revision': subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),
 'setting_rejected': removed, 'fixed_200ms': fixed,
 'matrix': 'NOTRUN', 'preflight': 'BLOCKED' if removed or fixed else 'MANUAL_REVIEW_REQUIRED',
 'reason': 'Do not run 50/200/1000ms as an environment-only comparison without verifying effective configuration.'},indent=2))
raise SystemExit(2 if removed or fixed else 3)
