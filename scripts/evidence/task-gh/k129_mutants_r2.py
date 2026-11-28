#!/usr/bin/env python3
"""K129 round 2 mutants: each applied alone to a copy of the built branch tree, then the gate and the two unit tests run.

usage: k129_mutants_r2.py TREE WORKDIR OUTFILE      (on the test host; TMPDIR set by the caller)
TREE is a built branch tree; each mutant is a copy of it in WORKDIR/<name> with one source edit, rebuilt with make.
Prints one line per mutant: name, then the exit code of the gate (tests/test_k129_idle_appender.py),
tests/test_append_idle_publish.py and ./tests/test_open_interface.
"""
import shutil, subprocess, sys
from pathlib import Path

tree, work, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
MUT = {
    # the idle test measures the BURST (time since the last publication), not the last write
    'burst-age': ('src/client/efs_fuse/open.c',
                  'now > r->append_last_ms &&\n           now - r->append_last_ms >= 1000',
                  'now > r->append_burst_ms &&\n           now - r->append_burst_ms >= 1000'),
    # claim (mark publishing) before the stripe is tried
    'mark-before-trylock': ('src/client/efs_fuse/append.c',
                  '''        if (efs_qlock_trylock(amu, ino, "idle") != EFS_OK) {
            efs_wait_scope_leave(&scope);
            continue;
        }
        struct efs_watch pub = {0};
        if (!efs_open_append_idle_begin(ino, now, &pub)) {
            efs_buf_pressure_unlock(amu);
            efs_wait_scope_leave(&scope);
            continue;
        }''',
                  '''        struct efs_watch pub = {0};
        if (!efs_open_append_idle_begin(ino, now, &pub)) {
            efs_wait_scope_leave(&scope);
            continue;
        }
        if (efs_qlock_trylock(amu, ino, "idle") != EFS_OK) {
            efs_wait_scope_leave(&scope);
            continue;
        }'''),
    # the burst is emptied at the end of the publication, not at the claim
    'burst-not-emptied-at-take': ('src/client/efs_fuse/open.c',
                  '''        append_pub_start(r, pub);
        r->append_burst = 0;
        r->append_burst_ms = 0;
        ok = 1;''',
                  '''        append_pub_start(r, pub);
        ok = 1;'''),
    # a write in flight does not keep its row from being idle
    'inflight-ignored': ('src/client/efs_fuse/open.c',
                  'return r->append_burst && !r->append_inflight && now',
                  'return r->append_burst && now'),
    # a row can be taken more than once in a pass
    'once-per-pass-removed': ('src/client/efs_fuse/open.c',
                  '''        if (r->apass == pass)
            break; /* rotated rows: the rest of the list was visited */''', ''),
}
# the "burst-not-emptied" mutant must still end the burst somewhere: empty it in done on success
EXTRA = {'burst-not-emptied-at-take': ('src/client/efs_fuse/open.c',
         '        if (rc == EFS_OK)\n            r->append_handoff_ms = done_ms + 100;',
         '        if (rc == EFS_OK) {\n            r->append_burst = 0;\n            r->append_handoff_ms = done_ms + 100;\n        }')}
res = []
for name, (f, a, b) in MUT.items():
    d = work / name
    if d.exists():
        shutil.rmtree(d)
    subprocess.run(['cp', '-a', str(tree), str(d)], check=True)
    for (ff, aa, bb) in [(f, a, b)] + ([EXTRA[name]] if name in EXTRA else []):
        p = d / ff
        s = p.read_text()
        assert aa in s, (name, ff)
        p.write_text(s.replace(aa, bb, 1))
    subprocess.run('make -j8 efs-fuse tests/test_open_interface >build.log 2>&1', shell=True, cwd=d, check=True)
    rcs = []
    for cmd in ('python3 tests/test_k129_idle_appender.py', 'python3 tests/test_append_idle_publish.py', './tests/test_open_interface'):
        r = subprocess.run(cmd + f' > {name}.{len(rcs)}.out 2>&1', shell=True, cwd=d, timeout=300)
        rcs.append(r.returncode)
    line = f'{name} gate={rcs[0]} idle_publish={rcs[1]} open_interface={rcs[2]}'
    print(line, flush=True)
    with open(out, 'a') as o:
        o.write(line + '\n')
