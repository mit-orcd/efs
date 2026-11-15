#!/usr/bin/env python3
"""T2 exact surviving call-site mutants from nuc review r6 mk6.py/mk6b.py.

Run on AMD: python3 scripts/evidence/k122/report_loop_mutants.py ARTIFACT_DIR
Retains every source, generated harness and log outside Git. A compiler/setup
failure or timeout is never a kill. Baseline is pinned devel, unchanged.
"""
from pathlib import Path
import os
import subprocess
import sys

root = Path(__file__).resolve().parents[3]
out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)
source = (root/'src/client/write.c').read_text()
reset = '        prev_sig = 0; /* a resend after BUSY/NET is not two STALE rounds in a row */\n'
streak = '            report_streak_note(&streaks, &nstreaks, crecs, cn);\n'
oldbreak = "                break; /* rc is the host's STALE */\n"
mutants = {
    'r2-zero-only-on-busy': (reset, reset.replace('prev_sig = 0;', 'if (rc == EFS_ERR_BUSY) prev_sig = 0;')),
    'r4-view-seed-moves-per-round': ('            uint64_t view_h = 1469598103934665603ull; /* what the pull',
        '            uint64_t view_h = 1469598103934665603ull + (uint64_t)rounds; /* what the pull'),
    'r5-zero-in-stale-branch-too': (streak, streak+'            prev_sig = 0;\n'),
    'r8b-exit-break-never-taken': (oldbreak, "                if (rounds > 1000000) break; /* rc is the host's STALE */\n"),
    # Additional fix mutant, kept separate from the four original survivors.
    'inode-stale-exit-removed': ('            if (!cn)\n                break;\n            uint32_t k;',
        '            uint32_t k;'),
}
baseline = os.environ.get('K122_BASELINE_SOURCE')
cases = {'head': source, 'baseline': Path(baseline).read_text() if baseline else
    subprocess.check_output(['git','show',
        'ac1862cc5e4200c0e8a055d03f650a559495d179:src/client/write.c'],cwd=root,text=True)}
for name,(old,new) in mutants.items():
    assert source.count(old)==1, name
    cases[name]=source.replace(old,new)
failed = False
for name,s in cases.items():
    d=out/name;d.mkdir(exist_ok=True);p=d/'write.c';p.write_text(s)
    env=dict(os.environ,K122_WRITE_SOURCE=str(p),K122_HARNESS_DIR=str(d))
    with (d/'run.log').open('w') as log:
        try:
            r=subprocess.run([sys.executable,str(root/'tests/test_k122_report_loop.py')],
                cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=10)
            rc=r.returncode
        except subprocess.TimeoutExpired:
            rc=124
    text=(d/'run.log').read_text()
    # Runtime assert is required for negative controls; compilation alone is no evidence.
    killed=rc not in (0,124) and 'Assertion' in text and 'failed' in text
    okay=(rc==0) if name=='head' else killed
    print(f'{name}: rc={rc} '+('PASS' if name=='head' and okay else 'KILLED' if killed else 'FAIL/SETUP/TIMEOUT'),flush=True)
    (d/'exit-code').write_text(str(rc)+'\n')
    failed |= not okay
sys.exit(int(failed))
