#!/usr/bin/env python3
"""W170: published benchmark writes must survive in an independent FUSE reader.

Three private TCP/O_DIRECT members, 1 GiB quota each. Checked publication,
exact byte/EOF/count checks, wrong-length/corrupt-payload refusal, strict stop.
No application retry and no acceptance of unpublished or failed writes.
"""
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

ROOT = Path(__file__).resolve().parents[1]
if not k.fuse_ok():
    print('NOTRUN: published benchmark requires FUSE prerequisites')
    raise SystemExit(0)
k.EFSD = ROOT / 'efsd'  # Normal production daemon, no test hooks.
env = {key: value for key, value in os.environ.items() if not key.startswith('EFS_')}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-w170-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'bench', [1, 2, 3], env)
m = None

def bench(*args, ok=True):
    cmd = [str(ROOT/'efs-bench'), c.ep(1), *map(str, args)]
    r = subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=90)
    print('$', ' '.join(cmd), '\n', r.stdout, r.stderr, flush=True)
    assert (r.returncode == 0) == ok, (r.returncode, r.stdout, r.stderr)
    return r.stdout

try:
    c.start(1, quota='1G')
    c.start(2, join=1, quota='1G')
    c.start(3, join=1, quota='1G')
    c.wait_members((1, 2, 3), 3)
    c.wait_voters((1, 2, 3), lambda n, v: k.voters_ok(n, v, 3))
    total, writers = 2*1024*1024+68, 3
    out = bench('--size', total, '--io-size', '64K', '--workers', writers, '--id', 170)
    assert f'BENCH_OK kind=write logical_bytes={total} ' in out, out
    # A failed name collision cannot overwrite a previous benchmark fixture.
    bench('--size', total, '--workers', writers, '--id', 170, ok=False)
    meta = subprocess.run([str(ROOT/'efs-bench'), c.ep(1), '--meta', '--export', 'default', '--files', '5',
                           '--dirs', '2', '--size', '4099', '--workers', '2', '--phases', 'mkdir,create', '--keep',
                           '--id', '18446744073709551615'], env=dict(env, EFS_OPID_TRACE_VERBOSE='1'), text=True,
                          capture_output=True, timeout=90)
    assert meta.returncode == 0, (meta.returncode, meta.stdout, meta.stderr)
    # K236: each file with data is created held (a pending open) and released afterwards (flags 4, CLEAR_PENDING).
    held_creates = re.findall(r'kind=RETAINED_CREATE ', meta.stderr)
    releases = re.findall(r'kind=LEASE ino=\d+ flags=4\b', meta.stderr)
    assert (len(held_creates), len(releases)) == (5, 5), f'held creates, releases: {len(held_creates)}, {len(releases)}'
    # Start the reader only after the benchmark processes (and their caches) exit.
    m = k.Mount(c, 3, 'cold-reader')
    parents = sorted(m.path.glob('bench-data-170-w*'))
    assert [p.name for p in parents] == [f'bench-data-170-w{i}' for i in range(writers)]
    assert all([p.name for p in d.iterdir()] == ['payload'] for d in parents)
    for i in range(writers):
        want = total//writers + (i < total%writers)
        data = (m.path/f'bench-data-170-w{i}/payload').read_bytes()
        assert len(data) == want and data == b'A'*want, (i, len(data), want)
    meta = sorted(m.path.glob('bench-meta-*-d*'))
    assert len(meta) == 2 and all('-18446744073709551615-d' in p.name for p in meta), meta
    files = [p for d in meta for p in d.iterdir()]
    assert len(files) == 5
    assert all(p.read_bytes() == b'A'*4099 for p in files)
    out = bench('--read', '--size', total, '--io-size', '16M', '--workers', writers, '--id', 170)
    assert f'BENCH_OK kind=read logical_bytes={total} ' in out, out
    out = bench('--read', '--time', '.05', '--workers', writers, '--id', 170)
    assert 'BENCH_OK kind=read' in out, out
    bench('--read', '--size', total+3, '--workers', writers, '--id', 170, ok=False)
    target = m.path/'bench-data-170-w0/payload'
    with target.open('r+b', buffering=0) as f:
        f.write(b'B')
        os.fsync(f.fileno())
    out = bench('--read', '--size', total, '--workers', writers, '--id', 170, ok=False)
    assert 'BENCH_FAIL kind=read' in out, out
    # K236: while efs-bench writes a file, a mount that reads it is not given its cache rights (the members take a
    # publication without them for a file nobody holds, and a holder's later write-back could replace the bytes).
    held = k.Mount(c, 2, 'holder', env=dict(env, EFS_DCACHE_TRACE='1'))
    writer = subprocess.Popen([str(ROOT/'efs-bench'), c.ep(1), '--size', '256M', '--io-size', '4K', '--workers', '1',
                               '--time', '2.5', '--id', '171'], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        path = held.path/'bench-data-171-w0/payload'
        deadline = time.monotonic() + 30
        while not path.exists():   # the file is held from its create: no need to wait for the write to be under way
            assert writer.poll() is None and time.monotonic() < deadline, 'setup: efs-bench created nothing'
            time.sleep(0.02)
        fd = os.open(path, os.O_RDONLY)
        try:
            for _ in range(4):   # the third data operation asks for the rights
                os.pread(fd, 1, 0)
            ino, seen = os.fstat(fd).st_ino, os.fstat(fd).st_size
        finally:
            os.close(fd)
        before = held.text()
        out = writer.communicate(timeout=60)[0].decode()
        views = [line for line in before.splitlines() if f'delegation observe ino={ino} ' in line]
        assert views, 'setup: the mount never asked about the file'
        assert not [line for line in views if ' owner=1 ' in line], \
            'a mount was given cache rights of a file efs-bench is writing: ' + views[-1]
        assert writer.returncode == 0 and 'BENCH_OK kind=write' in out, out
        # More was published after the mount's reads: the bench was still writing, holding the file, when they ran.
        assert seen < path.stat().st_size, f'setup: efs-bench had published all {seen} bytes before the mount read'
    finally:
        if writer.poll() is None:
            writer.kill()
            writer.wait()
        held.close()
    print('W170 published benchmark: exact cold FUSE bytes/EOF/count, metadata payloads, same-API reads and negative controls PASS', flush=True)
finally:
    print('W170 fixture:', work, flush=True)
    try:
        if m is not None:
            stop = subprocess.run([str(ROOT/'scripts/client.sh'), 'stop', str(m.path)],
                                  env=env, capture_output=True, text=True, timeout=180)
            print(stop.stdout, stop.stderr, flush=True)
            assert stop.returncode == 0 and not os.path.ismount(m.path), 'reader stop failed; stores preserved'
            assert m.p.wait(timeout=30) == 0
            m.log.close()
        for i, proc in c.procs.items():
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
            assert proc.wait(timeout=60) == 0, (i, 'daemon stop failed')
            record = c.dir/f'n{i}/log/efsd.exit'
            assert 'outcome=orderly' in record.read_text(), record.read_text()
    finally:
        original_error = sys.exc_info()[1]
        try:
            c.stop_all()
        except Exception as cleanup_error:
            if original_error is None:
                raise
            print(f'W170 cleanup also failed: {cleanup_error!r}', file=sys.stderr, flush=True)
    for log in c.dir.glob('*.log'):
        print(f'==== {log.name} ====\n{log.read_text(errors="replace")}', flush=True)
