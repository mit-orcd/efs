"""Runs tests/k387_cap_cell.py unmodified (runpy, module globals kept), then dumps its per-op timings (ops) for percentiles.
Usage: wrap_driver.py ARM ROUND OUTDIR; env as for the driver (K387_MOUNTS, K387_WRITERS, EFS_STORE_ROOT, TMPDIR)."""
import json, runpy, sys
from pathlib import Path
arm, rnd, out = sys.argv[1], sys.argv[2], sys.argv[3]
sys.argv = ['tests/k387_cap_cell.py', arm, rnd, out]
g = runpy.run_path('tests/k387_cap_cell.py', run_name='k387cap_driver')
g['main']()
Path(out, 'ops.json').write_text(json.dumps([{k: v for k, v in o.items()} for o in g['ops']]))
