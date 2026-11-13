#!/usr/bin/env python3
"""Review driver (K122 round 4). Copy to scripts/evidence/task-gb/rv4.py of the tree it tests.

usage: rv4.py MODE WRITERS SECONDS [--chunks N] [--readers N] [--tail S]
 MODE whole : one shared file, one chunk, writers alternate over 2 mounts
      multi : shared file, each pwrite covers --chunks whole chunks at offset 0
      solo  : 1 writer, 1 mount, whole chunk
      own   : WRITERS writers, each its own file, alternate over 2 mounts
 --tail S : after SECONDS the writers of mount B stop; the writers of mount A go on S more seconds (reported apart).
 --readers N : N readers on a third mount (node 3, no writer) sample the extent. Per chunk: one writer's whole image or
               'mixed'. Across chunks of one sample: all the same (writer, iteration) or 'split'.
 Tag: every 8-byte word is (writer+1:2, iteration:6) big endian.
 Prints one RESULT line (json)."""
import json, os, re, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

CS = 128 * 1024


def tag(w, i):
    return struct.pack('>HHI', w + 1, (i >> 32) & 0xffff, i & 0xffffffff)


def uniform(buf):
    if len(buf) % 8 or not buf or buf != buf[:8] * (len(buf) // 8):
        return None
    w, hi, lo = struct.unpack('>HHI', buf[:8])
    return w - 1, (hi << 32) | lo


def logcount(mounts):
    logs = ''.join(m.text() for m in mounts)
    return {key: len(re.findall(pat, logs)) for key, pat in
            (('report_stale', r'report-stale:'), ('replayed0', r'report-stale:.* replayed=0\b'),
             ('retained', r'report-stale:.* retained=[1-9]'), ('report_loop', r'report-loop '),
             ('sync_fail', r'report-sync-fail'), ('stalled', r'publish-stalled'), ('stuck', r'report-stuck'))}


def stats(sel, el, writers_in):
    lat = sorted(e - s for (w, s, e, it, err) in sel if not err)
    allcalls = [e - s for (w, s, e, it, err) in sel]
    errs = {}
    for (w, s, e, it, err) in sel:
        if err:
            errs[err] = errs.get(err, 0) + 1
    return dict(ops_s=round(len(lat) / el, 1), eio=errs.get(5, 0), other={str(x): n for x, n in errs.items() if x != 5},
                p50_ms=round(lat[len(lat) // 2] * 1e3, 1) if lat else None,
                longest_s=round(max(allcalls), 2) if allcalls else None,
                min_acked=min(sum(1 for x in sel if x[0] == w and not x[4]) for w in writers_in) if writers_in else None)


def main(argv):
    opts, a, i = {}, [], 0
    while i < len(argv):
        if argv[i].startswith('--'):
            opts[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            a.append(argv[i])
            i += 1
    mode, writers, seconds = a[0], int(a[1]), float(a[2])
    nreaders = int(opts.get('readers', 0))
    nchunks = int(opts.get('chunks', 1))
    tail = float(opts.get('tail', 0))
    assert k.fuse_ok(), 'NOTRUN: needs FUSE'
    work = Path(tempfile.mkdtemp(prefix='rv4-', dir=os.environ['TMPDIR']))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    out = dict(spec=' '.join(argv), tree=str(Path(__file__).resolve().parents[3].name))
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        mounts = [k.Mount(c, 1, 'ma')] if mode == 'solo' else [k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')]
        rmount = k.Mount(c, 3, 'rd') if nreaders else None
        nm = len(mounts)
        size = CS * nchunks if mode == 'multi' else CS

        def path(w, m):
            return mounts[m].path / (f'f{w}' if mode == 'own' else 'f')
        fds = [os.open(path(w, w % nm), os.O_WRONLY | os.O_CREAT, 0o644) for w in range(writers)]
        ops = [[] for _ in range(writers)]   # (w, start, end, iteration, errno or 0)
        t_begin = time.monotonic()
        t_mid = t_begin + seconds
        t_end = t_mid + tail

        def wloop(w):
            it = 0
            stop = t_end if (tail and w % nm == 0) else t_mid
            while time.monotonic() < stop:
                it += 1
                data = tag(w, it) * (size // 8)
                t0 = time.monotonic()
                err = 0
                try:
                    os.pwrite(fds[w], data, 0)
                    os.fsync(fds[w])
                except OSError as e:
                    err = e.errno
                ops[w].append((w, t0, time.monotonic(), it, err))

        rd = [dict(n=0, mixed=0, zero=0, split=0, short=0, err=0, first_bad=None, first_split=None) for _ in range(nreaders)]

        def rloop(r):
            st = rd[r]
            while time.monotonic() < t_end:
                try:
                    fd = os.open(rmount.path / 'f', os.O_RDONLY)
                    buf = os.pread(fd, size, 0)
                    os.close(fd)
                except OSError:
                    st['err'] += 1
                    time.sleep(0.02)
                    continue
                if not buf:
                    time.sleep(0.01)
                    continue
                st['n'] += 1
                if len(buf) != size:
                    st['short'] += 1
                seen = set()
                for ci in range(len(buf) // CS):
                    b = buf[CS * ci:CS * (ci + 1)]
                    if not b.strip(b'\0'):
                        st['zero'] += 1
                        st['first_bad'] = st['first_bad'] or f'zero chunk {ci} len {len(buf)}'
                        continue
                    u = uniform(b)
                    if u is None or not (0 <= u[0] < writers):
                        st['mixed'] += 1
                        st['first_bad'] = st['first_bad'] or f'mixed chunk {ci} head {b[:16].hex()} tail {b[-16:].hex()}'
                        continue
                    seen.add(u)
                if len(seen) > 1:
                    st['split'] += 1
                    st['first_split'] = st['first_split'] or str(sorted(seen)[:4])
                time.sleep(0.01)

        th = [threading.Thread(target=wloop, args=(w,)) for w in range(writers)]
        th += [threading.Thread(target=rloop, args=(r,)) for r in range(nreaders)]
        [t.start() for t in th]
        mid_log = None
        if tail:
            # mount B's writers stop at t_mid; a call that began before t_mid may still run. Wait for them.
            time.sleep(seconds)
            for w in range(writers):
                if w % nm == 1:
                    th[w].join()
            t_quiet = time.monotonic()
            mid_log = logcount(mounts)
        [t.join() for t in th]
        el = time.monotonic() - t_begin
        for fd in fds:
            try:
                os.close(fd)
            except OSError:
                pass
        flat = [x for o in ops for x in o]
        if tail:
            out['contended'] = stats([x for x in flat if x[1] < t_mid], seconds, range(writers))
            out['contended']['log'] = mid_log
            tl = [x for x in flat if x[1] >= t_quiet]
            end_log = logcount(mounts)
            out['tail'] = stats(tl, t_end - t_quiet, [w for w in range(writers) if w % nm == 0])
            out['tail']['log'] = {key: end_log[key] - mid_log[key] for key in end_log}
            out['tail']['quiet_after_s'] = round(t_quiet - t_mid, 2)
        out.update(elapsed=round(el, 1), **stats(flat, el, range(writers)))
        viol = []
        if mode in ('whole', 'multi'):
            data = (rmount or k.Mount(c, 3, 'fresh')).path.joinpath('f').read_bytes()
            last_ack = [max([x for x in o if not x[4]], key=lambda x: x[3], default=None) for o in ops]
            last_try = [o[-1][3] if o else 0 for o in ops]
            if len(data) != size:
                viol.append(f'final length {len(data)}')
            fin = set()
            for ci in range(len(data) // CS):
                b = data[CS * ci:CS * (ci + 1)]
                u = uniform(b)
                if u is None or not (0 <= u[0] < writers):
                    viol.append(f'chunk {ci}: not one image (head {b[:16].hex()} tail {b[-16:].hex()})')
                    continue
                fin.add(u)
                w, it = u
                la = last_ack[w]
                if la is None or it < la[3] or it > last_try[w]:
                    viol.append(f'chunk {ci}: writer {w} iteration {it}, last acked {la and la[3]}, last tried {last_try[w]}')
                    continue
                mine = next(x for x in ops[w] if x[3] == it)
                for w2 in range(writers):
                    if w2 != w and last_ack[w2] and last_ack[w2][1] > mine[2]:
                        viol.append(f'chunk {ci}: final image writer {w} it {it} returned at {mine[2] - t_begin:.3f}s, but writer {w2} '
                                    f'it {last_ack[w2][3]} began at {last_ack[w2][1] - t_begin:.3f}s and was acknowledged')
            out['final_images'] = len(fin)
        out['final_violations'] = viol[:6]
        out['readers'] = rd
        out['log'] = logcount(mounts)
        m = re.findall(r'report-loop .*', ''.join(mm.text() for mm in mounts))
        out['loop_sample'] = m[:2]
        out['load'] = round(os.getloadavg()[0], 1)
    finally:
        c.stop_all()
        bad = out.get('eio') or out.get('final_violations') or any(s['mixed'] or s['zero'] for s in out.get('readers', []))
        if bad or os.environ.get('RV_KEEP'):
            out['kept'] = str(work)
        else:
            subprocess.run(['rm', '-rf', str(work)])
    print('RESULT ' + json.dumps(out), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
