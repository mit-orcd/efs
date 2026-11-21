#!/usr/bin/env python3
"""K131 gate: open() on a second mount while the first renames over the name never fails ENOENT.

Runs scripts/evidence/k126/rename_open.py (3 loopback members, 2 mounts, 1,000 renames) and requires
0 ENOENT, 0 read errors, 0 wrong content, and at most ESTALE_BOUND opens failing ESTALE (the kernel
re-walks the path once; a second replacement inside that single retry surfaces ESTALE, K131 residue).
Skips (NOTRUN) without FUSE."""
import json, subprocess, sys
from pathlib import Path
ESTALE_BOUND = int(sys.argv[1]) if len(sys.argv) > 1 else 6
root = Path(__file__).resolve().parents[1]
p = subprocess.run([sys.executable, str(root / 'scripts/evidence/k126/rename_open.py')], capture_output=True, text=True, timeout=240)
out = p.stdout + p.stderr
if 'NOTRUN' in out:
    print(out.strip()); sys.exit(0)
line = [l for l in out.splitlines() if l.startswith('RENAME-OPEN ')]
assert p.returncode == 0 and line, out[-2000:]
r = json.loads(line[0][len('RENAME-OPEN '):])
estale = r['other_open_errors'].get('116', 0)
other = {k: v for k, v in r['other_open_errors'].items() if k != '116'}
print(line[0])
assert r['enoent'] == 0, 'ENOENT on open: %d' % r['enoent']
assert not other and not r['read_errors'] and r['bad_content'] == 0, (other, r['read_errors'], r['bad_content'])
assert estale <= ESTALE_BOUND, 'ESTALE %d > %d' % (estale, ESTALE_BOUND)
print('K131 rename/open: 0 ENOENT, %d ESTALE (bound %d) PASS' % (estale, ESTALE_BOUND))
