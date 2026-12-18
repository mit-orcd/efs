#!/usr/bin/env python3
"""K133 measurement (Task HE): store bytes per member and acknowledged rewrites of a rewrite run.

  TMPDIR=<dir> python3 k133_run.py SECONDS [ROTATE_SECONDS]   (run from the tree root; 0 or absent: no remount)

Three members (8G quota), two mounts (n1, n2), four writers rewrite the 8 chunks (128 KiB) of one file, each with
one pwrite of a whole image of its own byte plus fsync. With ROTATE_SECONDS every writer pauses, both mounts are
unmounted (the session is revoked) and mounted again. Every 30 s the bytes and files of each member's data/ are
printed. At the end: one acknowledged write of a final image through a mount, then reads of it through the live mounts
and fresh cold mounts on all three members must equal it, and `assert_replicas_identical` must hold. Prints
`RESULT {json}`: acked rewrites, errors, samples, peak and final bytes per member.

Strict exit (Codex 501; POSIX terms): pwrite() must return the full image length (a short count is not an
acknowledgment; EFS: a wrong count fails the run); fsync() and close() must return 0; a writer that raises or stops
making progress fails; every writer must complete at least one acknowledged rewrite. Byte cap: no member's sampled
bytes (peak, final, and the post-write observation) may exceed K133_CAP_MB (default 128 MiB per member, the candidate
cutoff for the 900-second shape: fixed samples peaked at 69-106 MB, devel at 9,127 MB; bytes, files kept for diagnosis).
Observations: a sample needs every member's data/ to be readable; lstat ENOENT (reclaimed concurrently) is skipped,
any other error (unavailable root, failed traversal) makes the observation invalid. Missing or invalid observations
(no sample for a member, the pre-final-overwrite endpoint or the post-write observation) exit 2: INCONCLUSIVE, never a
pass. Exit 0 only when all checks hold; 1 on any failed check."""
import json, os, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
CS, NCH = 128 * 1024, 8
secs = float(sys.argv[1]); rot = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0
work = Path(tempfile.mkdtemp(prefix='k133r-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)


CAP = int(os.environ.get('K133_CAP_MB', 128)) * 1024 * 1024
INVALID = []   # observations that could not be taken: inconclusive


def store(n, when):
    """(bytes, files, valid) of member n's data/. ENOENT on a file is a concurrent reclaim; any other error invalidates."""
    root = c.dir / f'n{n}' / 'data'
    if not root.is_dir():
        INVALID.append(f'{when}: n{n} data/ missing'); return 0, 0, False
    b = f = 0
    bad = []
    def onerr(e):
        bad.append(f'{e.filename}: {e.strerror}')
    for r, _d, fs in os.walk(root, onerror=onerr):
        for x in fs:
            try:
                b += os.lstat(os.path.join(r, x)).st_size; f += 1
            except FileNotFoundError:
                pass
            except OSError as e:
                bad.append(f'{x}: {e.strerror}')
    if bad:
        INVALID.append(f'{when}: n{n} traversal: {bad[:3]}'); return b, f, False
    return b, f, True


ok = False
try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1, quota='8G')
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    mounts = [k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')]
    gen = [0]

    def open_all():
        gen[0] += 1
        return [os.open(mounts[w % 2].path / 'f', os.O_WRONLY | os.O_CREAT, 0o644) for w in range(4)]
    fds = open_all()
    t0 = time.monotonic(); stop = t0 + secs
    res = [dict(ok=0, err={}) for _ in range(4)]
    gate = threading.Event(); gate.set()
    busy = [0]; lock = threading.Lock()

    def loop(w):
        img = bytes([w + 1]) * (CS * NCH)
        while time.monotonic() < stop:
            gate.wait()
            with lock:
                busy[0] += 1
            try:
                n = os.pwrite(fds[w], img, 0)
                if n != len(img):
                    res[w]['short'] = res[w].get('short', 0) + 1   # not an acknowledgment
                    continue
                os.fsync(fds[w]); res[w]['ok'] += 1
            except OSError as e:
                res[w]['err'][e.errno] = res[w]['err'].get(e.errno, 0) + 1
                time.sleep(0.05)
            except Exception as e:   # a lost writer fails the run, never a silent end
                res[w]['exc'] = repr(e)
                return
            finally:
                with lock:
                    busy[0] -= 1
    th = [threading.Thread(target=loop, args=(w,)) for w in range(4)]
    [t.start() for t in th]
    samples, nxt_s, nxt_r = [], 0.0, rot
    while time.monotonic() < stop:
        time.sleep(1)
        el = time.monotonic() - t0
        if el >= nxt_s:
            nxt_s += 30
            s = {'t': round(el), 'acked': sum(r['ok'] for r in res),
                 'store': [store(n, f't={round(el)}') for n in (1, 2, 3)]}
            samples.append(s); print('SAMPLE', json.dumps(s), flush=True)
        if rot and el >= nxt_r and time.monotonic() < stop - 10:
            gate.clear()
            while True:
                with lock:
                    if not busy[0]:
                        break
                time.sleep(0.05)
            for fd in fds:
                os.close(fd)
            for m in mounts:
                m.close()
            mounts = [k.Mount(c, 1, f'ma{gen[0]}'), k.Mount(c, 2, f'mb{gen[0]}')]
            fds[:] = open_all(); nxt_r += rot
            gate.set()
    [t.join() for t in th]
    for fd in fds:
        os.close(fd)
    final = [store(n, 'pre-final-overwrite') for n in (1, 2, 3)]
    # The last acknowledged write: one image, then every view must equal it.
    img = bytes([0xA5]) * (CS * NCH)
    fd = os.open(mounts[0].path / 'f', os.O_WRONLY)
    put = os.pwrite(fd, img, 0)
    assert put == len(img), f'final write short: {put}'
    os.fsync(fd); os.close(fd)
    post = [store(n, 'post-write') for n in (1, 2, 3)]
    views = [(m.path / 'f').read_bytes() for m in mounts]
    for n in (1, 2, 3):
        m = k.Mount(c, n, f'cold{n}'); views.append((m.path / 'f').read_bytes()); m.close()
    reads_equal = all(v == img for v in views)
    k.assert_replicas_identical(c)
    peak = [max([s['store'][i][0] for s in samples] or [0]) for i in range(3)]
    out = dict(secs=secs, rotate=rot, cap_bytes=CAP, acked=sum(r['ok'] for r in res), acked_each=[r['ok'] for r in res],
               errors=[r['err'] for r in res], short=[r.get('short', 0) for r in res],
               writer_exc=[r.get('exc') for r in res], remounts=gen[0] - 1, final_store=final, post_store=post,
               peak_bytes=peak, samples=samples, invalid=INVALID,
               reads_equal=reads_equal, replicas_identical=True)
    print('RESULT', json.dumps(out), flush=True)
    failed = [f'writer {w} made no acknowledged rewrite' for w in range(4) if res[w]['ok'] == 0] + \
             [f'writer {w}: {x}' for w, x in enumerate(r.get('exc') for r in res) if x] + \
             [f'writer {w}: short pwrite {r["short"]}' for w, r in enumerate(res) if r.get('short')] + \
             [f'writer {w}: errno {e}' for w, r in enumerate(res) for e in r['err']] + \
             [f'member {n}: {b} bytes over the {CAP} cap' for n, b in enumerate(peak, 1) if b > CAP] + \
             [f'member {n}: final {final[n-1][0]} / post {post[n-1][0]} bytes over the cap'
              for n in (1, 2, 3) if max(final[n-1][0], post[n-1][0]) > CAP] + \
             ([] if reads_equal else ['a read after the final write differs from the image'])
    if failed:
        print('K133 FAIL:', '; '.join(failed), flush=True)
    if INVALID or any(not s['store'][i][2] for s in samples for i in range(3)) or not all(
            x[2] for x in (final + post)) or not samples:
        print('K133 INCONCLUSIVE: missing or invalid observation: ' + '; '.join(INVALID[:6] or ['no sample']), flush=True)
        inconclusive = True
    else:
        inconclusive = False
    ok = reads_equal and not failed and not inconclusive
    if inconclusive:
        ok = None
    for m in mounts:
        m.close()
finally:
    c.stop_all()
    if ok:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('kept', work)
sys.exit(0 if ok else (2 if ok is None else 1))
