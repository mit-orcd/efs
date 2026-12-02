#!/usr/bin/env python3
"""K190 C step 2: mutants of the wave code that tests/test_k190_wave.py must kill (run in a built tree, a copy).

usage: wave_mutants.py TREE   (TREE: a built copy of the repository; its src/server/raft_host.c is patched and restored)
Each mutant is applied, the fault efsd rebuilt, and the named mode of the test (or the named script, `py:`) run: it must FAIL.
"""
import re, subprocess, sys
from pathlib import Path

tree = Path(sys.argv[1])
src = tree / 'src/server/raft_host.c'
orig = src.read_text()

MUTANTS = [
    ('skip the shared DECIDE for one set', 'none',
     '    for (i = 0; i < n && rc == EFS_OK; i++) {\n        uint32_t len = pack_decide(',
     '    for (i = 0; i < n && rc == EFS_OK; i++) {\n        if (i == 1) continue;\n        uint32_t len = pack_decide('),
    ('RESOLVE with the wrong verdict for one set', 'none',
     'pack_resolve(cmd, &w[i].s.t, w[i].s.parts.shard[j], EFS_TXN_COMMIT);',
     'pack_resolve(cmd, &w[i].s.t, w[i].s.parts.shard[j], i == 1 ? EFS_TXN_ABORT : EFS_TXN_COMMIT);'),
    ('the again flag left set after a wave', 'py:tests/test_k190_wave_again.py',
     'again = 0; /* K211: a new id is for the first set only; the wave\'s sets are decided under this one */', ''),
    ('PROTO from the wave\'s RESOLVE unmapped', 'proto',
     'else if (rc == EFS_ERR_PROTO) /* the one-set path\'s answer (host_pub_set_settled): an ABORT stands first */\n        rc = EFS_ERR_STALE;', ''),
]
bad = 0
try:
    for name, mode, old, new in MUTANTS:
        assert orig.count(old) == 1, (name, orig.count(old))
        src.write_text(orig.replace(old, new))
        subprocess.run(['make', '-s', '-j6', 'tests/faults/efsd'], cwd=tree, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cmd = ['python3', mode[3:]] if mode.startswith('py:') else ['python3', 'tests/test_k190_wave.py', mode]
        r = subprocess.run(cmd, cwd=tree, capture_output=True, text=True, timeout=300)
        killed = r.returncode != 0
        bad += not killed
        print(f'{"KILLED" if killed else "SURVIVED"}: {name} (mode {mode})', flush=True)
finally:
    src.write_text(orig)
    subprocess.run(['make', '-s', '-j6', 'tests/faults/efsd'], cwd=tree, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
sys.exit(1 if bad else 0)
