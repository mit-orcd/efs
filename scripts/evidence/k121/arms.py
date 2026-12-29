#!/usr/bin/env python3
"""K121: after truncate() failed, a write()+fsync() the caller saw succeed: can the held first copy still cut it?

usage: [K121_J=1..5] arms.py ARM   (C, A-entry, A-propose, B, B-propose), from the root of a tree built with EFS_FAULTS=1 and the holds of
hooks.py, with EFS_STORE_ROOT, EFS_MOUNT_ROOT, TMPDIR and EFS_EVIDENCE_PORTS set. One three-member loopback cluster
per run; nothing is removed.
  C          no hold: truncate() succeeds, then the write (control)
  A-entry    the truncate's copies are held before the capture; its barrier's END does not get out
  A-propose  held after the capture, before the proposal; END blocked
  B          as A-entry, and the write's REPORT is held after its pack until the copy has run
  B-propose  the same with the copy held after the capture
K121_J=j     8 chunks, cut to 6 chunks+100, write at chunk 64+j (past the cut, on an uncut lane); else chunk 0
K121_BELOW=1 with K121_J: write at chunk j, below the cut, where the server's repack does the work
K121_SWEEP=1 the truncate sweep is held until after the first read, then read again
K121_GAP=s, K121_NOKEEP=1, K121_STOP=1: see the constants below.
Exit 0 PASS or the write was refused to the caller, 1 FAIL (fsync() said 0 and the bytes are gone), 2 NOTRUN."""
import os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

ARM = sys.argv[1]
assert ARM in ('C', 'A-entry', 'A-propose', 'B', 'B-propose'), ARM
SIZE, CUT, OFF, LEN = 200000, 50000, 100000, 20000
J = int(os.environ.get('K121_J', '0'))
if J:  # the unit case: a chunk past the cut, on lane J, whose data ends below the cut, so the shrink does not fence it
    CS = 131072
    SIZE, CUT, OFF = 8 * CS, 6 * CS + 100, (J if os.environ.get('K121_BELOW') == '1' else 64 + J) * CS
LINES = re.compile(r'truncate|EFS_FAULT_\w+_FILE (held|released)|report-busy|report pub |report-repack|report-receipt|history-retire|K121 ')
GAP = os.environ.get('K121_GAP')            # release the REPORT this long after the shrink applied
STOP = os.environ.get('K121_STOP') == '1'   # members 1 and 2 stopped over the proposal; no test drop switch, no END block
NOKEEP = STOP or os.environ.get('K121_NOKEEP') == '1'  # the gone-caller drop (K204) is left on
APPLIED = re.compile(r'^(\S+) .*applied truncate-lazy .*kind=1 rc=0', re.M)


def release(fifo):
    """Let every request blocked on the fifo go on, and later ones pass. False: nothing was blocked."""
    try:
        fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        return False
    os.unlink(fifo)
    os.close(fd)
    return True


def logs(c):
    return {i: c.last_run(i) for i in (1, 2, 3)}


def held(c, name, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if any(f'{name} held' in t for t in logs(c).values()):
            return True
        time.sleep(0.05)
    return False


def main():
    work = Path(tempfile.mkdtemp(prefix='k121-' + ARM + '-', dir=os.environ['TMPDIR']))
    gate = {n: str(work / n) for n in ('h_before', 'h_propose', 'h_report', 'h_end', 'h_sweep')}
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1', EFS_FAULT_TRUNC_KEEP_CALLER='1',
               EFS_FAULT_TRUNC_HOLD_BEFORE_FILE=gate['h_before'],
               EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE=gate['h_propose'],
               EFS_FAULT_REPORT_HOLD_APPEND_FILE=gate['h_report'],
               EFS_FAULT_BARRIER_CANCEL_BLOCK_FILE=gate['h_end'],
               EFS_FAULT_TRUNC_SWEEP_HOLD_FILE=gate['h_sweep'])
    sweep_held = os.environ.get('K121_SWEEP') == '1'  # the truncate's sweep, which also fences lanes, does not run
    if NOKEEP:
        del env['EFS_FAULT_TRUNC_KEEP_CALLER']
    assert not STOP or ARM == 'B-propose', 'K121_STOP goes with B-propose'
    print(f'gap {GAP} stop {STOP} drop-left-on {NOKEEP}', flush=True)
    print(f'arm {ARM} size {SIZE} cut {CUT} write at {OFF} work {work}', flush=True)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    copy_gate = {'A-entry': 'h_before', 'B': 'h_before', 'A-propose': 'h_propose', 'B-propose': 'h_propose'}.get(ARM)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        maker = k.Mount(c, 1, 'maker')
        (maker.path / 'd').mkdir()
        if J:  # one chunk per fsync(), so that lane i's data ends at chunk i+1 and lanes below the cut are not fenced
            fd = os.open(maker.path / 'd' / 'f', os.O_WRONLY | os.O_CREAT, 0o644)
            for _ in range(8):
                assert os.write(fd, b'A' * CS) == CS
                os.fsync(fd)
            os.close(fd)
        else:
            (maker.path / 'd' / 'f').write_bytes(b'A' * SIZE)
        w = k.Mount(c, 1, 'w')   # never opened the file: holds no cache rights
        f = w.path / 'd' / 'f'
        assert f.stat().st_size == SIZE
        if sweep_held:
            open(gate['h_sweep'], 'w').close()
        if copy_gate:
            os.mkfifo(gate[copy_gate])
            if not STOP:
                open(gate['h_end'], 'w').close()
        tr = {}
        t0 = time.monotonic()

        def trunc():
            try:
                os.truncate(f, CUT)
                tr['rc'] = 'ok'
            except OSError as e:
                tr['rc'] = f'errno {e.errno} ({e.strerror})'
            tr['seconds'] = round(time.monotonic() - t0, 2)
        t = threading.Thread(target=trunc, daemon=True)
        t.start()
        if STOP:
            if not held(c, 'EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE', 7):
                print('RESULT NOTRUN: no copy was held before the proposal')
                return 2
            for i in (1, 2):
                os.kill(c.procs[i].pid, signal.SIGSTOP)
            print(f'members 1 and 2 stopped; copy released: {release(gate[copy_gate])}', flush=True)
        t.join(150)
        print(f'truncate({CUT}) returned {tr}', flush=True)
        if t.is_alive() or (copy_gate and tr['rc'] == 'ok') or (not copy_gate and tr['rc'] != 'ok'):
            print('RESULT NOTRUN: the order was not produced')
            return 2
        if copy_gate and not held(c, 'EFS_FAULT_TRUNC_HOLD_' + ('BEFORE' if copy_gate == 'h_before' else 'PROPOSE') + '_FILE', 5):
            print('RESULT NOTRUN: no copy of the truncate is held')
            return 2
        if not STOP:  # a stat() would wait for the stopped members
            print(f'size the caller sees after the call: {f.stat().st_size}', flush=True)

        wr = {}
        if ARM[0] == 'B':
            os.mkfifo(gate['h_report'])

        def write():
            step = 'open'
            try:
                fd = os.open(f, os.O_WRONLY)
                step = 'pwrite'
                wr['pwrite'] = os.pwrite(fd, b'Z' * LEN, OFF)
                step = 'fsync'
                os.fsync(fd)
                wr['fsync'] = 0
                step = 'close'
                os.close(fd)
                wr['close'] = 0
            except OSError as e:
                wr[step] = f'errno {e.errno} ({e.strerror})'
            wr['seconds'] = round(time.monotonic() - t1, 2)
        t1 = time.monotonic()
        wt = threading.Thread(target=write, daemon=True)
        wt.start()
        if STOP:
            time.sleep(1)
            for i in (1, 2):
                os.kill(c.procs[i].pid, signal.SIGCONT)
            print(f'members 1 and 2 continued at {round(time.monotonic() - t0, 2)} s; write so far {wr}', flush=True)
        if ARM[0] == 'B':
            if not held(c, 'EFS_FAULT_REPORT_HOLD_APPEND_FILE', 60):
                print(f'RESULT NOTRUN: no REPORT was held; write so far {wr}')
                return 2
            print(f'REPORT held after its pack; write so far {wr}', flush=True)
        else:
            wt.join(10)
            print(f'write before the copy is released: {wr}{" (still blocked)" if wt.is_alive() else ""}', flush=True)
        if copy_gate and not STOP:
            print(f'copy released: {release(gate[copy_gate])} at {round(time.monotonic() - t0, 2)} s after truncate() began',
                  flush=True)
            if GAP is None:
                time.sleep(5)
        if GAP is not None:
            end = time.monotonic() + 5
            while time.monotonic() < end and not any(APPLIED.search(x) for x in logs(c).values()):
                time.sleep(0.02)
            time.sleep(float(GAP))
        if ARM[0] == 'B':
            print(f'REPORT released: {release(gate["h_report"])}', flush=True)
        wt.join(150)
        print(f'write: {wr}', flush=True)
        for i, text in logs(c).items():
            for line in text.splitlines():
                if LINES.search(line):
                    print(f'n{i}| {line}', flush=True)
        every = '\n'.join(logs(c).values())  # the publish may be packed on any member
        a, h = APPLIED.search(every), re.search(r'^(\S+) .*REPORT_HOLD_APPEND_FILE held', every, re.M)
        print(f'order: publish held {h and h[1]}, shrink applied {a and a[1]}', flush=True)
        for name in ('w',):
            for line in (c.dir / f'{name}.log').read_text(errors='replace').splitlines():
                if 'K121 ' in line or 'report-stale' in line or 'putid miss' in line:
                    print(f'{name}| {line}', flush=True)
        late = bool(a and h and h[1] > a[1])  # packed after the shrink applied: not the order under test
        if copy_gate:
            if os.path.exists(gate['h_end']):
                os.unlink(gate['h_end'])
            time.sleep(2)
        r = k.Mount(c, 1, 'fresh')
        q = r.path / 'd' / 'f'
        size, got = q.stat().st_size, q.read_bytes()
        there = got[OFF:OFF + LEN] == b'Z' * LEN
        print(f'fresh mount: size {size}, len {len(got)}, the {LEN} bytes at {OFF} are there: {there}', flush=True)
        if sweep_held:
            os.unlink(gate['h_sweep'])
            time.sleep(8)
            r2 = k.Mount(c, 1, 'fresh2')
            q2 = r2.path / 'd' / 'f'
            size2, got2 = q2.stat().st_size, q2.read_bytes()
            there2 = got2[OFF:OFF + LEN] == b'Z' * LEN
            print(f'after the sweep ran: size {size2}, the bytes are there: {there2}', flush=True)
            size, there = min(size, size2), there and there2
        if wt.is_alive() or wr.get('fsync') != 0 or wr.get('pwrite') != LEN:
            print('RESULT REFUSED: the caller was not told the write is durable')
            return 0
        if late:
            print('RESULT NOTRUN: the publish was packed after the shrink had applied')
            return 2
        if size < OFF + LEN or not there:
            print('RESULT FAIL: fsync() returned 0 and the bytes are gone')
            return 1
        print('RESULT PASS: the acknowledged bytes stand')
        return 0
    finally:
        if STOP:
            for i in (1, 2):
                if i in c.procs:
                    os.kill(c.procs[i].pid, signal.SIGCONT)
        for g in ('h_before', 'h_propose', 'h_report'):
            release(gate[g])
        if os.path.exists(gate['h_sweep']):
            os.unlink(gate['h_sweep'])
        if os.path.exists(gate['h_end']):
            os.unlink(gate['h_end'])
        c.stop_all()
        print(f'kept {work}', flush=True)


sys.exit(main())
