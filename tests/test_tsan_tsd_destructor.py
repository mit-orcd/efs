#!/usr/bin/env python3
"""K343: a fuse worker cancelled inside read() runs its TSD destructors from the
forced unwind, inside ThreadSanitizer's read interceptor, where the destructor's
mutex calls are not tracked: TSan reports a race on data that is always locked
(g_reserved in credit_destroy, src/client/bufpool.c). tests/tsan.supp suppresses
that one function. This builds tests/tsan_tsd_destructor.c under TSan and
requires (1) a report without the suppression, so the entry is dropped when a
toolchain stops reporting, (2) a clean run with it."""
import os, shlex, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[1]
cc = shlex.split(os.environ.get('CC', 'cc'))
with tempfile.TemporaryDirectory(prefix='efs-tsd-') as d:
    exe = Path(d) / 'tsd'
    b = subprocess.run(cc + ['-g', '-O1', '-pthread', '-fsanitize=thread',
                             str(root / 'tests/tsan_tsd_destructor.c'), '-o', str(exe)],
                       capture_output=True, text=True)
    if b.returncode:
        sys.exit('tsd reproducer did not compile:\n' + b.stderr)
    def run(opts):
        env = dict(os.environ, TSAN_OPTIONS='detect_deadlocks=0 exitcode=66 ' + opts)
        return subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=120)
    bare = run('')
    if 'ThreadSanitizer: data race' not in bare.stderr or 'credit_destroy' not in bare.stderr:
        sys.exit('FAIL: TSan no longer reports a TSD destructor race (rc=%d): drop the credit_destroy '
                 'entry in tests/tsan.supp\n%s' % (bare.returncode, bare.stderr[-1500:]))
    supp = run('suppressions=' + str(root / 'tests/tsan.supp'))
    if supp.returncode or 'ThreadSanitizer' in supp.stderr:
        sys.exit('FAIL: tests/tsan.supp does not cover it (rc=%d)\n%s' % (supp.returncode, supp.stderr[-1500:]))
print('PASS: TSan reports the locked TSD destructor race; tests/tsan.supp covers it')
