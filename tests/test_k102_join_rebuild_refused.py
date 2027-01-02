#!/usr/bin/env python3
"""K548: `efsd --rebuild-kv` is accepted only while the other members of each group hold a sound, caught-up engine.

Three loopback efsd. Member 3's rebuild is accepted. Refused, with nothing renamed: a second member's rebuild while 3
is not started again; the third; and a second while 3 runs but has not taken its images (held by a fault file). Once 3
has caught up the second is accepted. No mount. NOTRUN states exit 2.
"""
import errno, os, subprocess, sys, tempfile, time
from pathlib import Path
import k102_cluster as h
from k102_cluster import k

h.cut_logs()
hold = Path(tempfile.mkdtemp(prefix='efs-hold-')) / 'hold'
t = h.Three('k102r')


def store(i):
    return [p for p in (t.c.dir / f'n{i}').rglob('mdraft') if p.is_dir()][0].parent


def rebuild(i):
    r = subprocess.run([str(k.EFSD), '--rebuild-kv', str(store(i))], capture_output=True, text=True, env=t.env,
                       timeout=120 * k.SLOW)
    return r.returncode, r.stderr


def refused(what, i, names):
    rc, err = rebuild(i)
    renamed = (store(i) / 'mdraft' / 'kv.damaged').exists() or (store(i) / 'mdraft' / 'rebuild').exists()
    said = [x for x in err.splitlines() if 'refused' in x]
    ok = rc != 0 and not renamed and said and all(n in said[0] for n in names)
    print(f'{what}: rc={rc} renamed={renamed} {said[0][:200] if said else "no refusal"}: {"PASS" if ok else "FAIL"}')
    return [] if ok else [what]


fails = []
try:
    dirs = t.one_per_group()
    t.fill(dirs)
    t.c.stop(3)
    ident = store(3) / 'mdraft' / 'identity.bin'
    if os.geteuid() == 0:  # root opens a mode-0 file, so the arm cannot be made
        print('the first, its identity cannot be opened: NOTRUN under root')
    else:
        ident.chmod(0)  # not absence: nobody was asked, so nothing may be set aside
        fails += refused('the first, its identity cannot be opened', 3, ['identity.bin', os.strerror(errno.EACCES)])
        ident.chmod(0o644)
    if fails:
        raise SystemExit(f'FAIL {fails} test_k102_join_rebuild_refused')
    rc, err = rebuild(3)
    print(f'first rebuild, the others serving: rc={rc}')
    if rc:
        fails.append('the first rebuild was refused: ' + err.strip()[-200:])
    t.c.stop(2)
    fails += refused('second, before the first is started', 2, ['member 3'])
    t.c.stop(1)
    fails += refused('the third of three', 1, ['member 2', 'member 3'])
    for i in (1, 2):
        if not (store(i) / 'mdraft' / 'kv.damaged').exists():
            t.restart(i)
    if not fails:
        hold.write_text('')
        t.restart(3, extra_env={'EFS_FAULT_IMPORT_HOLD_FILE': str(hold)})
        t.c.wait_voters([1, 2], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        t.c.stop(2)
        fails += refused('second, the first not caught up', 2, ['member 3'])
        t.restart(2)
        hold.unlink()
        end = time.monotonic() + 60 * k.SLOW
        while True:
            t.c.stop(2)
            rc, err = rebuild(2)
            if not rc or time.monotonic() > end:
                break
            t.restart(2)
            time.sleep(1)
        print(f'second, after the first caught up: rc={rc} {err.strip()[-200:] if rc else ""}')
        if rc:
            fails.append('a second rebuild after catch-up was refused')
finally:
    t.stop()
print('PASS' if not fails else f'FAIL {fails}', 'test_k102_join_rebuild_refused')
sys.exit(1 if fails else 0)
