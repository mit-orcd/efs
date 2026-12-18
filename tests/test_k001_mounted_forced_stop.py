#!/usr/bin/env python3
"""K001 mounted cell: a forced efsd stop is reported as forced (rc 3), never as success, and the cluster keeps serving.

POSIX/ops terms. Three private members and two mounts. Member 3 runs with its packer parked at shutdown
(EFS_FAULT_SHUTDOWN_PARK=packer) and the real 50 s total deadline. It is stopped through scripts/server_processes.py
stop-file, exactly as stop.sh does. While it stops, mounts on members 1 and 2 keep calling create/write/fsync/close/read.
Required: the stop script returns rc 3 (not 0, not 4) and says "stopped, forced, stores preserved" without an orderly
claim; efsd's own exit status is 3 and its exit record says outcome=forced rc=3 phase=packer with no durability barrier
reached; the stop ends within 55 s of the signal (the row's bound: 50 s deadline + 5 s report); every call of the load
returns its full count / 0 (the other two members form a quorum); no store file of member 3 is removed; after member 3
restarts on the same store and a fresh mount reads, every file written before and during the stop reads back exact.
Exits strict: any other rc, an orderly claim, a failed call, a missing file or a byte mismatch fails; NOTRUN is 77.
Arm --reporter-blocked (the row's 55 s bound: 50 s deadline + 5 s report): the exit-record helper is parked before its write
too (EFS_FAULT_SHUTDOWN_RECORD_PARK=write, a stalled storage root). efsd must still exit 3 within 55 s of the signal; with no
record from this pid the stop script reports 'outcome unknown' and rc 4 (never 0, never an orderly claim); the load, the
preserved store files and the exact read-back after restart are the same. Without T2 efsd never exits by itself.
Red (mutation): scripts/server_processes.py OUTCOME_RC with 'forced' mapped to 0 (the forced path reporting success):
the rc assertion fails.
"""
import os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'scripts/server_processes.py'
BOUND_S = 55
BLOCKED = '--reporter-blocked' in sys.argv


def payload(name, n=64 * 1024):
    return (name.encode() + b'|') * (n // (len(name) + 1) + 1)


def main():
    if not k.fuse_ok() or not (ROOT / 'tests/faults/efsd').exists():
        print('NOTRUN: needs FUSE and tests/faults/efsd')
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k001-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    problems, written = [], {}
    m1 = m2 = None
    try:
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1, extra_env=dict({'EFS_FAULT_SHUTDOWN_PARK': 'packer'}, **({'EFS_FAULT_SHUTDOWN_RECORD_PARK': 'write'} if BLOCKED else {})))
        c.expect_exit(3)    # after start(), which resets it: the forced exit is the test's doing
        c.wait_members([1, 2, 3], 3)
        m1, m2 = k.Mount(c, 1, 'one'), k.Mount(c, 2, 'two')

        def put(m, name):
            p = m.path / name
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            data = payload(name)
            n = os.write(fd, data)
            os.fsync(fd)
            os.close(fd)
            if n != len(data):
                raise OSError(f'{name}: short write {n}')
            written[name] = data
        for i in range(20):
            put(m1, f'before-{i}')
        store = c.dir / 'n3'
        (store / 'log').mkdir(exist_ok=True)
        pidfile = store / 'log/efsd.pid'
        pidfile.write_text(f'{c.procs[3].pid}\n')
        subprocess.run([sys.executable, str(HELPER), 'record', str(pidfile), str(store)], check=True, timeout=30)
        files_before = {str(q.relative_to(store)) for q in store.rglob('*')
                        if q.is_file() and q.relative_to(store).parts[0] != 'log' and not q.name.endswith('.new') and '.tmp' not in q.name}
        done, load_calls = threading.Event(), [0]

        def load():     # calls on the surviving members during the whole stop
            i = 0
            while not done.is_set():
                m = (m1, m2)[i % 2]
                try:
                    put(m, f'during-{i}')
                    got = (((m2, m1)[i % 2]).path / f'during-{i}').read_bytes()
                    if got != written[f'during-{i}']:
                        problems.append(f'during-{i}: read back {len(got)} bytes, not the written image')
                    load_calls[0] += 1
                except OSError as e:
                    problems.append(f'during-{i}: call failed {e!r}')
                    return
                i += 1
        t = threading.Thread(target=load)
        t.start()
        out = subprocess.run([sys.executable, str(HELPER), 'stop-file', str(pidfile), str(store)],
                             capture_output=True, text=True, timeout=BOUND_S + 30)
        # The helper stamps the interval itself: from just before the SIGTERM to the exit (pidfd readable).
        found = re.search(r'^stop-interval (\S+)$', out.stdout, re.M)
        took = float(found.group(1)) if found else float('inf')
        done.set()
        t.join(120)
        text = out.stdout + out.stderr
        print(f'stop-file rc {out.returncode} after {took:.6f} s: {text.strip()[:300]}', flush=True)
        want_rc = 4 if BLOCKED else 3
        if out.returncode != want_rc:
            problems.append(f'stop-file rc {out.returncode}, wanted {want_rc}; output {text.strip()[:200]!r}')
        say = 'outcome unknown' if BLOCKED else 'stopped, forced, stores preserved'
        if say not in text or 'orderly' in text.replace('not an orderly stop', ''):
            problems.append(f'stop output does not say {say!r} without an orderly claim: {text.strip()[:200]!r}')
        if not found:
            problems.append('no stop-interval line from the helper: no signal was sent')
        if took > BOUND_S:
            problems.append(f'the stop took {took:.6f} s, the row bounds it at {BOUND_S}.000 s')
        if c.procs[3].poll() != 3:
            problems.append(f'efsd exit status {c.procs[3].poll()}, wanted 3')
        recf = store / 'log/efsd.exit'
        rec = dict(l.split('=', 1) for l in recf.read_text().splitlines()[1:] if '=' in l) if recf.exists() else {}
        if BLOCKED:
            if rec.get('pid') == str(c.procs[3].pid):
                problems.append(f'the parked record helper still produced a record {rec}')
        elif rec.get('outcome') != 'forced' or rec.get('rc') != '3' or rec.get('phase') != 'packer':
            problems.append(f'exit record {rec}')
        elif any(rec.get(b) != 'not_reached' for b in ('put_sync', 'reclaim_journal', 'usage_flush')):
            problems.append(f'a durability barrier was reached or unrecorded: {rec}')
        if load_calls[0] == 0:
            problems.append('no call of the load completed during the stop')
        missing = files_before - {str(q.relative_to(store)) for q in store.rglob('*') if q.is_file()}
        if missing:
            problems.append(f'forced stop removed store files: {sorted(missing)[:5]}')
        # the other members keep serving after the stop, too
        put(m1, 'after-stop')
        c.procs.pop(3)
        c.start(3, extra_env={})
        c.wait_members([1, 2, 3], 3)
        m1.close(); m2.close(); m1 = m2 = None
        fresh = k.Mount(c, 3, 'fresh')
        for name, data in written.items():
            try:
                got = (fresh.path / name).read_bytes()
            except OSError as e:
                problems.append(f'{name}: read after restart failed {e!r}')
                continue
            if got != data:
                problems.append(f'{name}: {len(got)} bytes after restart, wanted {len(data)} exact')
        fresh.close()
        print(f'k001: {len(written)} files checked, {load_calls[0]} load calls during the stop; problems {len(problems)}', flush=True)
    finally:
        for m in (m1, m2):
            if m is not None:
                m.close()
        c.stop_all()
    if problems:
        print('K001 mounted forced stop: FAIL', *problems[:15], sep='\n  ')
        print('kept', work)
        return 1
    shutil.rmtree(work, ignore_errors=True)
    print('K001 mounted forced stop: PASS (rc 3 forced, within 55 s, stores preserved, others kept serving, files exact after restart)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
