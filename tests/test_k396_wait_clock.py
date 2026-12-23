#!/usr/bin/env python3
"""K396 unit (D64 clock). Builds tests/k396_wait_clock.c against the real
src/client/progress.c and bufpool.c with -DEFS_WAIT_HOOKS (stubs: clock, sleep,
net deadline). Cases: "i" (a room wait's grant ends the carried stall) and
"control" (no grant, no ack: the wait still ends) must be green. Case "ii" (acks
on the file do not reach a publish wait) is not fixed, it needs write.c: it is
expected red, printed as such, and fails this test once it turns green.
Exit 0 as above, 1 otherwise, 2 harness error. No mount, no daemon."""
import os, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src = root / 'tests' / 'k396_wait_clock.c'
work = Path(tempfile.mkdtemp(prefix='k396-'))
exe = work / 'k396_wait_clock'
cc = os.environ.get('CC', 'cc')
build = subprocess.run([cc, '-std=gnu11', '-DEFS_WAIT_HOOKS', '-DEFS_WAIT_B_MS=30000u',
                        '-Wall', '-Werror', '-I.', '-Iinclude', '-Isrc/client', '-pthread',
                        '-o', str(exe), str(src)], cwd=root, capture_output=True, text=True)
if build.returncode:
    print(build.stdout, build.stderr)
    sys.exit(2)
rc = 0
for case, want in (('i', 0), ('control', 0), ('ii', 1)):
    run = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=60)
    sys.stdout.write(run.stdout)
    if run.returncode not in (0, 1):
        print('K396 %s: harness error rc=%d %s' % (case, run.returncode, run.stderr))
        sys.exit(2)
    if run.returncode != want:
        print('K396 %s: unexpected %s' % (case, 'green, expect it now' if want else 'red'))
        rc = 1
    elif want:
        print('K396 ii: KNOWN RED, still open (not a pass)')
sys.exit(rc)
