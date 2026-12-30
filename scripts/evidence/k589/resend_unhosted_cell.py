#!/usr/bin/env python3
"""K590 mounted: a rename() resent to a member whose replica of the coordinator's group is halted.

    python3 scripts/evidence/k589/resend_unhosted_cell.py

Three members. Member 3 halts group 0 (EFS_FAULT_DIR_CORRUPT_FILE damages a directory of that group while it splits; only
its replica). Member 1 leads both groups and is held after a rename's DECIDE, before any RESOLVE
(EFS_FAULT_RENAME_HOLD_DECIDED_FILE), then SIGKILLed; group 2, which holds the receipt, is given to member 3, so the
mount's resend is served there. Which group coordinates a rename is by its transaction id, so up to 8 names are tried.

Each try prints the errno. PASS (exit 0): a resend that needed the other group returned 0 (member 3 logs the forward).
RED (exit 1): a rename ended with an error although the file moved. NOTRUN (exit 77): neither happened.
Built tree (make all tests/faults/efsd), EFS_STORE_ROOT set to the run's directory on the data volume."""
import os, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

CALL = r'''
import errno, os, sys, time
start = time.monotonic()
try:
    os.rename(sys.argv[1], sys.argv[2]); got = '0'
except OSError as e:
    got = errno.errorcode[e.errno]
print('%s %d' % (got, (time.monotonic() - start) * 1000), flush=True)
'''


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k590-', dir=os.environ.get('TMPDIR')))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    gate, mark = work / 'decided', work / 'damage'
    env['EFS_FAULT_RENAME_HOLD_DECIDED_FILE'] = str(gate)
    env['EFS_FAULT_DIR_SPREAD_MIN'] = '64'   # a directory splits at 64 entries, where the damage is made
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, extra_env={'EFS_FAULT_DIR_CORRUPT_FILE': str(mark)} if n == 3 else None)
        c.wait_members([1, 2, 3], 3)
        k.place_leaders(c, 1, groups=(0,))
        k.place_leaders(c, 1, groups=(2,))
        m = k.Mount(c, 2, 'w', env=env)
        dirs = {}
        for i in range(64):   # one directory of each group: big (group 0, to damage) and d (group 2, the destination)
            p = m.path / f'd{i}'
            os.mkdir(p)
            dirs.setdefault(os.stat(p).st_ino & 1, p)
            if len(dirs) == 2:
                break
        d, big = dirs[0], dirs[1]
        files = [m.path / f'f{j}' for j in range(8)]
        for i, f in enumerate(files):   # made in the root (inode in group 0), then moved into d: the resend's two names are
            f.write_bytes(b'x')         # in group 2 only, so nothing sends it on before the receipt is read
            files[i] = f.rename(d / f.name)
        mark.touch()
        for j in range(400):
            (big / f'e{j}').write_bytes(b'x')
            if 'INCOMPATIBLE' in c.last_run(3):
                break
        else:
            print('K590 cell NOTRUN: member 3 did not halt group 0')
            return 77
        print(next(x for x in c.last_run(3).splitlines() if 'INCOMPATIBLE' in x)[:160], flush=True)
        for j, f in enumerate(files):
            k.place_leaders(c, 1, groups=(0,))
            k.place_leaders(c, 1, groups=(2,))
            time.sleep(8)   # what an earlier try left is resolved
            target = d / f'g{j}'
            held = c.last_run(1).count('RENAME_HOLD_DECIDED_FILE held')
            os.mkfifo(gate)
            call = subprocess.Popen([sys.executable, '-c', CALL, str(f), str(target)], stdout=subprocess.PIPE, text=True)
            end = time.monotonic() + 30
            while c.last_run(1).count('RENAME_HOLD_DECIDED_FILE held') == held and time.monotonic() < end:
                time.sleep(0.02)
            if c.last_run(1).count('RENAME_HOLD_DECIDED_FILE held') == held:
                print(f'try {j}: no rename was held; it said {call.communicate(timeout=60)[0].strip()}')
                gate.rename(work / f'decided.{j}')
                continue
            seen = c.last_run(3).count('unhosted-coordinator')
            was = {n: len(c.last_run(n).splitlines()) for n in (2, 3)}
            m.p.send_signal(signal.SIGSTOP)   # the mount sends again only once member 3 leads group 2
            leaving = c.procs.pop(1)
            leaving.send_signal(signal.SIGKILL)
            leaving.wait(timeout=60)
            gate.rename(work / f'decided.{j}')   # disarmed: no later rename is held
            end, asked = time.monotonic() + 3.5, []   # if member 2 wins group 2, hand it to 3; short, because the
            while time.monotonic() < end:             # transaction is resolved by itself after 5 s
                rc, out = k.mgmt(c.env, 'raft-status', c.ep(3))
                if 'group2=node3' in out:
                    break
                if 'group2=node2' in out:
                    asked.append(k.mgmt(c.env, 'raft-step-down', c.ep(2), '2', str(c.node_id(3))))
                time.sleep(0.1)
            print(f'  group 2 at member 3: {"group2=node3" in out}; step-down answers:',
                  [(r, o.strip()[-60:]) for r, o in asked[-2:]], flush=True)
            m.p.send_signal(signal.SIGCONT)
            said = call.communicate(timeout=120)[0].split()
            sent_on = c.last_run(3).count('unhosted-coordinator') - seen
            for n in (2, 3):   # who answered the resend from the receipt, and who leads group 2
                for x in c.last_run(n).splitlines()[was[n]:]:
                    if 'opid-receipt' in x or 'unhosted' in x or ('group=2' in x and 'leader' in x.lower()):
                        print(f'  member {n}:', x[25:170])
            print('  raft-status member 3:', ' | '.join(k.mgmt(c.env, 'raft-status', c.ep(3))[1].split('\n'))[:300])
            c.start(1)
            c.wait_members([1, 2, 3], 3)
            moved = target.name in os.listdir(d) and f.name not in os.listdir(d)
            print(f'try {j}: rename {said[0]} after {said[1]} ms, moved={"yes" if moved else "no"}, sent on {sent_on}', flush=True)
            if said[0] != '0' and moved:
                print('K590 cell RED: rename() failed although the file moved')
                m.close()
                return 1
            if said[0] == '0' and sent_on:
                print('K590 cell PASS: the resend was sent to a member of both groups and rename() returned 0')
                m.close()
                return 0
        print('K590 cell NOTRUN: no resend needed the other group')
        m.close()
        return 77
    finally:
        if 'm' in locals() and m.p.poll() is None:
            m.p.send_signal(signal.SIGCONT)
        c.stop_all()
        print(f'logs: {work}')


if __name__ == '__main__':
    sys.exit(main())
