#!/usr/bin/env python3
"""Unmount during heavy writes with efs-fuse under ThreadSanitizer. Usage: tsan_unmount.py TREE RUNDIR

Builds efs-fuse in a copy of TREE under TMPDIR (tests/sanitizer_check.sh's tsan flags, plus
EFS_PUT_PHASE_DIAGNOSTICS=1 for the parked-upload counter), or takes EFS_TSAN_FUSE=PATH. Three members (plain fault
build); four writer processes write, fsync() and close files; member 2 is then stopped (SIGSTOP) so uploads queue, and
efs-fuse is unmounted: fusermount3 -u first (EBUSY is expected with open files; scripts/client.sh stop refuses a mount
in use too), then SIGTERM; member 2 continues 3 s later. The parked count is the mount's total over its life, not the
uploads parked at the signal. PASS: efs-fuse ends by itself within 180 s with status 0 or 15 and its session revoked, every file whose fsync()
or close() returned 0 reads complete on a new mount, and no ThreadSanitizer report. NOTRUN: no upload was parked
(the mount's T1_POOL line), or nothing was written."""
import errno, hashlib, os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

import cell

NAME = 'tsan_unmount'
os.environ['EFS_TEST_TSAN'] = '1'   # the harness waits longer for a sanitized mount (tests/sanitize_env.py)
tree, run = cell.setup(NAME, sys.argv[1], sys.argv[2], 900)
import k33_daemons as k  # noqa: E402

WRITERS, SIZE = 4, 8 << 20
# write a file, fsync, close; one line in ACK for each file that fsync() or close() said 0 for; stop at the first error.
WRITER = r'''
import errno, hashlib, os, sys, time
top, ack = sys.argv[1], open(sys.argv[2], 'w', buffering=1)
n = 0
while True:
    name, data = 'w%s-%04d' % (sys.argv[3], n), os.urandom(int(sys.argv[4]))
    step = 'open'
    try:
        fd = os.open(os.path.join(top, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        step, done = 'write', 0
        while done < len(data):
            done += os.write(fd, data[done:done + (1 << 20)])
        step = 'fsync'
        os.fsync(fd)
        ack.write('ack %s %s\n' % (name, hashlib.sha256(data).hexdigest()))
        step = 'close'
        os.close(fd)
    except OSError as e:
        ack.write('end %s %s %s\n' % (step, errno.errorcode.get(e.errno, e.errno), name))
        break
    n += 1
'''


def tsan_fuse():
    path = os.environ.get('EFS_TSAN_FUSE')
    if not path:
        bd = Path(tempfile.mkdtemp(prefix='efs-tsan-tree-', dir=os.environ['TMPDIR']))
        t0 = time.monotonic()
        tar = subprocess.Popen(['tar', '-C', str(tree), '-cf', '-', 'Makefile', 'include', 'src', 'deps', 'tests', 'scripts'],
                               stdout=subprocess.PIPE)
        subprocess.run(['tar', '-C', str(bd), '-xf', '-'], stdin=tar.stdout, check=True)
        assert tar.wait() == 0, 'copy of the tree failed'
        with open(bd / 'build.log', 'w') as log:
            subprocess.run(['make', '-s', '-C', str(bd), 'clean'], stdout=log, stderr=subprocess.STDOUT, check=True)
            rc = subprocess.run(['make', '-s', '-C', str(bd), '-j16', 'CC=' + os.environ.get('CC', 'gcc'),
                                 'EXTRA_DEFS=-fsanitize=thread -DEFS_PUT_PHASE_DIAGNOSTICS=1',
                                 'LDFLAGS=-lpthread -lm -ldl -libverbs -fsanitize=thread', 'efs-fuse'],
                                stdout=log, stderr=subprocess.STDOUT, timeout=600).returncode
        if rc:
            cell.end(NAME, 'NOTRUN', 'the tsan build of efs-fuse failed (rc=%d), %s' % (rc, bd / 'build.log'))
        path = str(bd / 'efs-fuse')
        print('built %s in %.0f s' % (path, time.monotonic() - t0), flush=True)
    nm = subprocess.run(['nm', path], capture_output=True, text=True)
    if '__tsan_init' not in nm.stdout:
        cell.end(NAME, 'NOTRUN', path + ' is not a ThreadSanitizer build')
    return Path(path).resolve()


def main():
    plain, sanitized = k.FUSE, tsan_fuse()
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = 'tcp'
    work = Path(tempfile.mkdtemp(prefix='efs-tsanum-', dir=os.environ['TMPDIR']))
    reports = work / 'reports'
    reports.mkdir()
    tsan = dict(env, TSAN_OPTIONS='log_path=%s halt_on_error=0 die_after_fork=0 detect_deadlocks=0 exitcode=66 '
                'suppressions=%s %s' % (reports / 'tsan', tree / 'tests/tsan.supp', os.environ.get('TSAN_OPTIONS', '')))
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    writers, acks, bad = [], [work / ('ack%d' % n) for n in range(WRITERS)], []

    def lines(kind):
        return [x.split()[1:] for a in acks if a.exists() for x in a.read_text().splitlines() if x.startswith(kind + ' ')]
    try:
        for i in (1, 2, 3):
            c.start(i, join=1 if i > 1 else None, quota='16G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)   # the member stopped below leads nothing
        k.FUSE = sanitized
        m = k.Mount(c, 1, 'w', env=tsan)
        for n in range(WRITERS):
            p = subprocess.Popen([sys.executable, '-c', WRITER, str(m.path), str(acks[n]), str(n), str(SIZE)], **k.NO_COPY)
            k.guard('pid', p.pid)
            writers.append(p)
        end = time.monotonic() + 120
        while time.monotonic() < end and len(lines('ack')) < 4 * WRITERS:
            time.sleep(0.5)
        time.sleep(5)
        before = len(lines('ack'))
        assert all(p.poll() is None for p in writers), 'a writer ended before the unmount: %s' % lines('end')
        os.kill(c.procs[2].pid, signal.SIGSTOP)
        time.sleep(3)
        um = subprocess.run([k.tool('fusermount3'), '-u', str(m.path)], capture_output=True, text=True, **k.NO_COPY)
        print('files acknowledged before the unmount: %d; writers running: %d; member 2 stopped; fusermount3 -u: rc=%d %s' %
              (before, sum(p.poll() is None for p in writers), um.returncode, um.stderr.strip()), flush=True)
        m.closing = True
        t0 = time.monotonic()
        if um.returncode:
            m.p.send_signal(signal.SIGTERM)
        time.sleep(3)
        os.kill(c.procs[2].pid, signal.SIGCONT)
        try:
            rc = m.p.wait(timeout=180)
        except subprocess.TimeoutExpired:
            rc = None
            bad.append('efs-fuse did not end within 180 s of the unmount')
        took = time.monotonic() - t0
        for p in writers:
            try:
                p.wait(timeout=60)
            except subprocess.TimeoutExpired:
                bad.append('writer %d still running 60 s after the unmount' % p.pid)
                p.kill()
                p.wait()
        text = m.text()
        print('efs-fuse: status %s after %.1f s; writers ended: %s' % (rc, took, sorted(' '.join(x[:2]) for x in lines('end'))), flush=True)
        if rc is not None:
            if rc not in (0, 15):
                bad.append('efs-fuse exit status %d' % rc)
            if 'session revoked at unmount' not in text or 'session end gave up' in text:
                bad.append('session not revoked at unmount')
        if m.mounted():
            bad.append('still mounted')
        for x in re.findall(r'session revoked at unmount.*|T1_POOL .*', text):
            print('mount log: ' + x, flush=True)
        try:
            m.close()
        except AssertionError as e:
            bad.append(str(e)[:300])
        k.FUSE = plain
        acked = lines('ack')
        r = k.Mount(c, 1, 'r', env=env)
        wrong = []
        for name, sha in acked:
            try:
                got = (r.path / name).read_bytes()
                if len(got) != SIZE or hashlib.sha256(got).hexdigest() != sha:
                    wrong.append((name, len(got)))
            except OSError as e:
                wrong.append((name, errno.errorcode.get(e.errno, e.errno)))
        print('new mount: %d acknowledged files read, %d wrong %s' % (len(acked), len(wrong), wrong[:8]), flush=True)
        if wrong:
            bad.append('%d of %d files whose fsync() returned 0 are not complete' % (len(wrong), len(acked)))
        r.close()
    finally:
        for p in c.procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
        for p in writers:
            if p.poll() is None:
                p.kill()
                p.wait()
        c.stop_all()
    found = [f for f in sorted(reports.iterdir()) if 'WARNING: ThreadSanitizer' in f.read_text(errors='replace')]
    if found:
        print(found[0].read_text(errors='replace')[:6000], flush=True)
        bad.append('%d ThreadSanitizer report files in %s' % (len(found), reports))
    print('logs %s' % c.dir, flush=True)
    if bad:
        return 'FAIL', '; '.join(bad)
    parked = re.search(r'T1_POOL parked=(\d+).*?high=(\d+) left=(\d+)', text)
    if not parked or parked.group(1) == '0':
        return 'NOTRUN', 'no upload was parked (%s)' % (parked.group(0) if parked else 'no T1_POOL line')
    return 'PASS', ('efs-fuse ended %.1f s after the unmount during writes (%s), %d acknowledged files complete, '
                    '%s uploads parked over the mount life (high=%s, left=%s at the end), no tsan report') % (
        took, 'SIGTERM' if um.returncode else 'fusermount3 -u', len(acked), *parked.groups())


if __name__ == '__main__':
    if not k.FUSE.exists() or not k.fuse_ok():
        cell.end(NAME, 'NOTRUN', 'needs FUSE and a built tree')
    try:
        verdict = main()
    except Exception as e:
        verdict = 'FAIL', repr(e)[:1500]
    cell.end(NAME, *verdict)
