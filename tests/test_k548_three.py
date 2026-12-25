#!/usr/bin/env python3
"""K548 cell: one of three members with a damaged store halts, is rebuilt with `efsd --rebuild-kv`, and equals the
others again. Loopback efsd (the fault build only for a small snapshot window, so that logs are cut), efs-mgmt calls,
no mount. The damage is one inode row deleted offline, as in tests/test_k102_join_row_eio.py.

  (no argument)  the halt, the command beside a running efsd, a stop inside the rebuild, a second run, one peer down
  resync         plain `efs-mgmt raft-resync` on the halted member leaves it unable to lead; a restart after it is
                 only reported (it repairs a dropped row, so this is no proof that only a rebuild can)

Exit 0 PASS, 1 FAIL, 2 NOTRUN (the member did not halt).
"""
import os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

import k102_cluster as h
from sanitize_env import cflags, libefs

ALL = (1, 2, 3)
N = int(os.environ.get('K548_FILES', '200'))     # per group
MODE = sys.argv[1] if len(sys.argv) > 1 else 'rebuild'
REBUILD = h.ROOT / 'efsd'                         # the operator's binary, not the fault build
os.environ.setdefault('EFS_FAULT_SNAP_BYTES', '8192')
assert REBUILD.exists(), 'NOTRUN: run make first'

# The shipped command stopped after step K548_STEP, on a real member store (REBUILD_CUT is compile-time only).
CUT = r'''
#include <stdlib.h>
#include <unistd.h>
static int stop_at;
#define REBUILD_CUT(step) do { if ((step) == stop_at) _exit(7); } while (0)
#include "server/kv_rebuild.c"
int main(int argc, char **argv)
{
    char err[512];
    stop_at = atoi(argv[2]);
    return efs_kv_rebuild(argv[1], err, sizeof(err));
}
'''

t = h.Three('k548')
c = t.c
env = {k: v for k, v in c.env.items() if not k.startswith('EFS_FAULT_')}
files = []      # (parent, name, ino)


def store():
    return c.dir / 'n3'


def mdraft():
    return store() / 'mdraft'


def rebuild(i=3):
    r = subprocess.run([str(REBUILD), '--rebuild-kv', str(c.dir / f'n{i}')], env=env, capture_output=True, text=True,
                       timeout=120 * h.k.SLOW)
    print(f'efsd --rebuild-kv n{i}: rc={r.returncode} {r.stderr.strip().splitlines()[-1]}', flush=True)
    return r


def untouched(i):
    return [p for p in ('rebuild', 'kv.new', 'kv.damaged') if (c.dir / f'n{i}' / 'mdraft' / p).exists()]


def status(i):
    return h.k.mgmt(c.env, 'raft-status', c.ep(i))[1]


def point(i):
    """What member i, leading both groups, answers for every name: {name: fields of lookup and getattr}."""
    h.k.place_leaders(c, i)
    out = {}
    for parent, name, ino in files:
        rows = []
        for op, args in (('lookup', (parent, name)), ('getattr', (ino,))):
            st, _, text = t.call(i, op, *args)
            assert st == 0, f'member {i} raft-{op} {name}: {text.strip()}'
            line = next(x for x in text.splitlines() if x.startswith(f'raft-{op} '))
            rows.append(re.sub(r' primary=\d+', '', line))
        out[name] = rows
    return out


def converged(what):
    end = time.monotonic() + 120 * h.k.SLOW
    while not all(f'import installed group={g} ' in c.last_run(3) for g in (0, 2)):
        assert time.monotonic() < end, f'{what}: no image installed for both groups\n{c.last_run(3)[-3000:]}'
        c.check_alive()
        time.sleep(0.2)
    log = c.last_run(3)      # this start: before any transfer below, member 3 must not have led a group with no image
    for g in (0, 2):
        led = log.find(f'group={g} became leader')
        assert led < 0 or log.find(f'import installed group={g} ') < led, f'{what}: led group {g} before its image'
    h.k.assert_replicas_identical(c, nodes=[1, 2, 3])
    assert 'inconsistent rows' not in c.last_run(3), c.last_run(3)[-3000:]
    answers = {i: point(i) for i in (1, 2, 3)}
    assert answers[1] == answers[2] == answers[3], f'{what}: point lookups differ between members'
    h.k.place_leaders(c, 3)
    for g, d in dirs.items():
        name = f'{what}-{g}'
        files.append((d, name, t.make(3, d, name)))
    h.k.assert_replicas_identical(c, nodes=[1, 2, 3])
    print(f'CONVERGED {what}: {len(files)} names equal by lookup and getattr at members 1, 2, 3; key digests equal '
          f'on both groups; member 3 led both and committed a create in each', flush=True)


def baseline():
    global dirs, link
    h.k.place_leaders(c, 1)
    dirs = t.one_per_group()
    for g, d in dirs.items():
        for n in range(N):
            files.append((d, f'f{g}-{n}', t.make(1, d, f'f{g}-{n}')))
    out = t.call(1, 'create', dirs[0], 's', 0o120777, 'target')[2]
    link = int(re.search(r'ino=(\d+)', out).group(1))
    assert t.group(link) == 0, out
    h.k.assert_replicas_identical(c, nodes=[1, 2, 3])


def halt():
    """Member 3 misses the unlink, loses the symlink's row, and halts when it applies the unlink."""
    c.stop(3)
    end = time.monotonic() + 30 * h.k.SLOW
    while t.call(1, 'unlink', dirs[0], 's')[0] != 0:
        assert time.monotonic() < end, 'the unlink did not commit'
        time.sleep(0.2)
    t.damage('drop', 3, link)
    t.restart(3)
    end = time.monotonic() + 30 * h.k.SLOW
    while time.monotonic() < end and 'inconsistent rows' not in c.last_run(3):
        time.sleep(0.2)
    said = [x for x in c.last_run(3).splitlines() if 'inconsistent rows' in x]
    if not said:
        print('NOTRUN: member 3 did not halt', status(3))
        sys.exit(2)
    print(said[0])
    time.sleep(3)
    # raft-status says nothing about a rows halt (its halted: line is for unreadable or unsupported entries)
    show(3)
    assert 'efsd --rebuild-kv STORAGE' in said[0]
    led = can_lead(3)
    assert not led, f'the halted member leads groups {led}'
    print('HALTED: member 3 leads no group')


def show(i):
    print('\n'.join(x for x in status(i).splitlines() if x.startswith('  group') or 'halted' in x), flush=True)


def can_lead(i):
    """The groups an operator transfer can move to member i."""
    me, led = c.node_id(i), []
    for g in (0, 2):
        now = c.leader_placement(1)[g]
        if now != me:
            by = next(j for j in ALL if c.node_id(j) == now)
            h.k.mgmt(c.env, 'raft-step-down', c.ep(by), str(g), str(me))
        time.sleep(3)
        if c.leader_placement(1)[g] == me:
            led.append(g)
    return led


def log_cut(i):
    return {int(g): int(s) for g, s in re.findall(r'group (\d+) hosted=1 .*?snap=(\d+)', status(i))}


def down_peer(peer):
    """Rebuild and start member 3 while `peer` is down. Safety only: the command says both must be up."""
    ref = point(1)      # while all three are up: placement needs every member's report
    print(f'peer {peer} will stop; leaders are {c.leader_placement(1)} (node ids)')
    c.stop(3)
    (mdraft() / 'kv.damaged').rename(mdraft() / f'kv.damaged.before-down{peer}')
    probe = [files[0], files[-1]]
    assert rebuild().returncode == 0
    c.stop(peer)
    t.restart(3)
    seen, end = {}, time.monotonic() + 30 * h.k.SLOW
    while time.monotonic() < end:
        for parent, name, ino in probe:
            st, _, text = t.call(3, 'getattr', ino)
            seen[st] = seen.get(st, 0) + 1
            assert st != 1, f'peer {peer} down: member 3 said not found for {name}: {text}'
            if st == 0:
                line = next(x for x in text.splitlines() if x.startswith('raft-getattr '))
                assert re.sub(r' primary=\d+', '', line) == ref[name][1], (name, line, ref[name][1])
        time.sleep(0.5)
    installed = [g for g in (0, 2) if f'import installed group={g} ' in c.last_run(3)]
    st3 = status(3)
    print(f'WINDOW peer {peer} down, 30 s: getattr status at member 3 -> times {seen}; images installed for groups '
          f'{installed}', flush=True)
    print('\n'.join(x for x in st3.splitlines() if x.startswith('  group')))
    for g in (0, 2):
        if g not in installed:
            assert not re.search(rf'group {g} hosted=1 role=LEADER ', st3), f'member 3 leads {g} with no image'
    t.restart(peer)
    converged(f'peer{peer}back')


try:
    baseline()
    halt()
    if MODE == 'resync':
        for g in (0, 2):
            rc, out = h.k.mgmt(c.env, 'raft-resync', c.ep(3), str(g))
            print(f'raft-resync {g}: rc={rc} {out.strip()}', flush=True)
        time.sleep(30)     # what it does, not how fast: the halted member is left this long
        show(3)
        print('\n'.join(x for x in c.last_run(3).splitlines()
                        if 'resync' in x or 'import' in x or 'stays out' in x)[:3000])
        led = can_lead(3)
        print(f'RESYNC without restart: member 3 can lead groups {led}')
        h.k.place_leaders(c, 1)
        c.stop(3)
        t.restart(3)
        time.sleep(30)
        show(3)
        try:
            h.k.assert_replicas_identical(c, nodes=[1, 2, 3])
            same = True
        except AssertionError as e:
            same = False
            print(str(e)[:2000])
        print(f'RESYNC then restart: digests_equal={same} rows line again='
              f'{"inconsistent rows" in c.last_run(3)} member 3 can lead groups {can_lead(3)}')
        print(('PASS' if not led else 'FAIL') + ' test_k548_three resync')
        sys.exit(0 if not led else 1)

    cut = {i: log_cut(i) for i in ALL}
    print(f'log cut (snap index per group): {cut}')
    for i in (3, 1):     # beside the halted member, and beside a sound one
        r = rebuild(i)
        assert r.returncode == 1 and 'running efsd' in r.stderr and not untouched(i), (r.stderr, untouched(i))

    argv = list(c.procs[3].args)
    c.stop(3)
    with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as d:
        (Path(d) / 'cut.c').write_text(CUT)
        subprocess.run(['cc', '-std=gnu11', '-w', *cflags(), '-I', str(h.ROOT / 'include'), '-I', str(h.ROOT / 'src'),
                        '-I', str(h.ROOT / 'src/common'), f'{d}/cut.c', libefs(), '-lpthread', '-o', f'{d}/cut'],
                       check=True)
        for step in (3, 4):      # before the old engine is moved, then between the two renames
            assert subprocess.run([f'{d}/cut', str(mdraft()), str(step)]).returncode == 7
            left = untouched(3) + (['kv'] if (mdraft() / 'kv').exists() else [])
            r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60 * h.k.SLOW)
            print(f'stopped after step {step}: mdraft holds {left}; start rc={r.returncode} '
                  f'{r.stderr.strip().splitlines()[-1]}', flush=True)
            assert r.returncode == 1 and 'unfinished rebuild' in r.stderr, r.stderr
    assert rebuild().returncode == 0 and untouched(3) == ['kv.damaged']

    kv = (mdraft() / 'kv').stat().st_ino
    r = rebuild()        # a second run, before any start
    assert r.returncode == 1 and 'earlier rebuild' in r.stderr and (mdraft() / 'kv').stat().st_ino == kv, r.stderr
    t.restart(3)
    converged('rebuilt')

    c.stop(3)
    r = rebuild()        # a second run on the now sound store
    assert r.returncode == 1 and 'earlier rebuild' in r.stderr, r.stderr
    (mdraft() / 'kv.damaged').rename(mdraft() / 'kv.damaged.first')
    print(f'log cut before the next rebuild: {log_cut(1)} at member 1')
    assert rebuild().returncode == 0
    t.restart(3)
    converged('again')

    down_peer(2)                          # member 1 stays leader of both groups
    ref = point(2)
    c.stop(3)
    (mdraft() / 'kv.damaged').rename(mdraft() / 'kv.damaged.leader-down')
    assert rebuild().returncode == 0
    c.stop(2)                             # the leader of both groups is the one that is down
    t.restart(3)
    time.sleep(30)
    st3 = status(3)
    installed = [g for g in (0, 2) if f'import installed group={g} ' in c.last_run(3)]
    made = t.call(1, 'create', dirs[0], 'alone', 0o100644)[0]
    print(f'WINDOW leader down, after 30 s: images installed {installed}; create at member 1 status={made}', flush=True)
    print('\n'.join(x for x in (status(1) + st3).splitlines() if x.startswith('  group')))
    if not installed:
        assert made != 0, 'a create committed with one sound member'
    t.restart(2)
    converged('leaderback')
    now = point(3)
    assert all(now[n] == ref[n] for n in ref), 'rows differ from before the rebuild'
    print('PASS test_k548_three')
finally:
    t.stop()
