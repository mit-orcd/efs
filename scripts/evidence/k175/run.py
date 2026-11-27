#!/usr/bin/env python3
"""Run a k33 script with daemon ports from 18900-18999 (the nuc rule) and time its own file syscalls.
usage (from the tree under test): run.py SCRIPT. K175_SYS=file gets `epoch_end op us rc name` for every open,
unlink and listdir this process makes under the AO test directory (what a client sees, kernel and FUSE included)."""
import os, pathlib, runpy, socket, sys, time
sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k


def free_ports(n):
    out = []
    for p in range(18900, 19000):
        with socket.socket() as s:
            try: s.bind(('127.0.0.1', p))
            except OSError: continue
        out.append(p)
        if len(out) == n: return out
    raise AssertionError('no free port in 18900-18999')


k.free_ports = free_ports
real_stop_all = k.Cluster.stop_all


def stop_all(self):
    real_stop_all(self)  # logs are read here: a passing test deletes its work directory next
    # the assertion exists only in a fault build: say which daemon was started and whether it carries it
    print(f"K175-BIN {k.EFSD} assertion_compiled={b'coordinator asked inside a KV read section' in k.EFSD.read_bytes()}",
          file=sys.stderr, flush=True)
    for i in self.ports:
        f = self.dir / f'n{i}.log'
        if not f.exists(): continue
        hit = 'coordinator asked inside a KV read section' in f.read_text(errors='replace')
        print(f"K175-LOG node {i} assert {'FIRED' if hit else 'clear'}", file=sys.stderr, flush=True)


k.Cluster.stop_all = stop_all
if os.environ.get('K175_SYS'):
    log = open(os.environ['K175_SYS'], 'a', buffering=1)

    def timed(owner, attr, op):
        real = getattr(owner, attr)

        def call(path, *a, **kw):
            if 'ao-stable' not in str(path): return real(path, *a, **kw)
            name = op
            if op == 'open':
                mode = a[0] if a else kw.get('mode', 'r')
                name = 'open-create' if set(mode) & set('wxa') else 'open-read'
            t, rc = time.monotonic(), 'ok'
            try:
                return real(path, *a, **kw)
            except OSError as e:
                rc = str(e.errno)
                raise
            finally:
                log.write(f'{time.time():.3f} {name} {int((time.monotonic() - t) * 1e6)} {rc} {os.path.basename(str(path))}\n')
        setattr(owner, attr, call)

    timed(pathlib.Path, 'open', 'open')
    timed(pathlib.Path, 'unlink', 'unlink')
    timed(os, 'listdir', 'listdir')
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
