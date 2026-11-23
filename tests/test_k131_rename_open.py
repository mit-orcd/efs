#!/usr/bin/env python3
"""K131 gate: opens on a second mount while the first renames over / unlinks the name never fail ENOENT wrongly.

1. scripts/evidence/k126/rename_open.py (3 loopback members, 2 mounts, 500 renames) with four reader threads on the
   second mount: O_RDONLY, O_WRONLY, O_WRONLY|O_TRUNC, O_WRONLY|O_CREAT. Required: 0 ENOENT in every mode, no other
   error, no wrong content, and at least FLOOR opens succeeded in every mode (a dead reader cannot pass).
   ESTALE reaching the application (K159: a second replacement inside the kernel's single re-walk) is reported
   and bounded: below BOUND of the successful opens of a mode. Before the K159 fix it was 11 % (O_RDONLY), 3 %
   (O_WRONLY, O_CREAT) and 0.6 % (O_TRUNC) of opens; after step 1 about 4 to 7 per 1,000 renames in 5,600 to 20,000 opens per mode and run
   (docs/status/2026-11/k159-design-20261122.md).
2. scripts/evidence/k131/unlink_open.py: a really unlinked name and a never-existing name end as ENOENT, never ESTALE.
Skips (NOTRUN) without FUSE."""
import json, os, subprocess, sys
from pathlib import Path
FLOOR = 100  # opens per mode: the lowest healthy run (500 renames, load 26 to 45) had 799; 8x margin
BOUND = 0.01  # K159: at most 7 ESTALE in 5,600 opens (0.0013) over 3 mixed runs with the K159 server wait; 0.105 before it (devel fails O_RDONLY and O_WRONLY)
root = Path(__file__).resolve().parents[1]
env = dict(os.environ, K131_MODES='rdonly,wronly,trunc,creat', K126_ROUNDS='500')
p = subprocess.run([sys.executable, str(root / 'scripts/evidence/k126/rename_open.py')], capture_output=True, text=True, timeout=240, env=env)
out = p.stdout + p.stderr
if 'NOTRUN' in out:
    print(out.strip()); sys.exit(0)
line = [l for l in out.splitlines() if l.startswith('RENAME-OPEN ')]
assert p.returncode == 0 and line, out[-2000:]
r = json.loads(line[0][len('RENAME-OPEN '):])
print(line[0])
assert not r['read_errors'] and r['bad_content'] == 0, (r['read_errors'], r['bad_content'])
for mode, c in r['modes'].items():
    estale = c['other_open'].get('116', 0)
    other = {k: v for k, v in c['other_open'].items() if k != '116'}
    assert c['enoent'] == 0, '%s: ENOENT on open: %d' % (mode, c['enoent'])
    assert not other, (mode, other)
    assert c['opens'] >= FLOOR, '%s: only %d opens succeeded' % (mode, c['opens'])
    assert estale < BOUND * c['opens'], '%s: ESTALE %d of %d opens' % (mode, estale, c['opens'])
    print('K131 %s: 0 ENOENT, %d ESTALE in %d opens' % (mode, estale, c['opens']))
u = subprocess.run([sys.executable, str(root / 'scripts/evidence/k131/unlink_open.py')], capture_output=True, text=True, timeout=240)
print((u.stdout + u.stderr).strip()[-1500:])
assert u.returncode == 0, 'unlinked or missing name did not end as ENOENT'
print('K131 rename/open: PASS')
