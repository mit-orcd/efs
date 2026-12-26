#!/usr/bin/env python3
"""K240: a REPORT without a publication id must not crash a member.

Since the K190 set code copies the REPORT's publication id on entry, a REPORT sent without one (the wire form with
EFS_REPORT_F_PUBID clear, what efs_client_rpc_report_dirty_raft sends) killed the member that served it with SIGSEGV; the
client's retry then killed the next one. Three members, one mount, the K13 probe (tests/live/client_put_ticket.c, mode
`noid`):
  one  one record at chunk 0 of an empty file, no id: published; another look through the mount shows 128 KiB.
  two  two records past the file's size, no id: they would be one set, which needs the id: refused whole (EFS_ERR_INVAL);
       the file keeps its size, so no other mount can see a new size over an unpublished chunk (K190).
After each: all three members are alive and no log holds a fatal signal. Skipped (NOTRUN) without FUSE.
"""
from sanitize_env import libefs  # K416: the libefs.a this harness links
import os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

for b in (k.EFSD, k.MGMT, k.FUSE, Path(libefs())):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not k.fuse_ok():
    print('K240 report without id: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
CS = 128 * 1024


claimed = []


def three_in_a_row(n):
    """The probe addresses member i at port+i-1: n free ports in a row, inside EFS_EVIDENCE_PORTS when that is set."""
    if k.LOW:  # a confined range: free_port walks it in order, so take ports until n in a row come
        got = []
        while len(got) < n:
            p = k.free_port()
            got = got + [p] if got and p == got[-1] + 1 else [p]
        return got
    for _ in range(200):
        p, first = k.claim_port()
        socks = [first]
        try:
            for q in range(p + 1, p + n):
                socks.append(k.claim_port(port=q)[1])
        except OSError:
            for s in socks:
                s.close()
            continue
        claimed.extend(socks)   # kept to the end: the Cluster holds beside them
        return list(range(p, p + n))
    raise AssertionError('no free ports in a row')


k.free_ports = three_in_a_row
work = Path(tempfile.mkdtemp(prefix='efs-k240-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', [1, 2, 3], env)
try:
    helper = work / 'probe'
    subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', f'-I{k.root}/include', str(k.root / 'tests/live/client_put_ticket.c'),
                    libefs(), '-pthread', '-lm', '-ldl', '-libverbs', '-o', str(helper)], check=True)
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    m = k.Mount(c, 1, 'm', env=env)
    f = m.path / 'f'
    os.close(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    ino = os.stat(f).st_ino
    port = c.ports[1]
    assert [c.ports[i] for i in (1, 2, 3)] == [port, port + 1, port + 2]

    def alive(step):
        dead = [i for i in (1, 2, 3) if not c.alive(i)]
        fatal = [i for i in (1, 2, 3) if 'fatal SIG' in (c.dir / f'n{i}.log').read_text(errors='replace')]
        assert not dead and not fatal, f'{step}: members dead {dead}, fatal signal in the log of {fatal}'

    def surrendered(step):
        # close() returns before the mount's RELEASE gives the file's right back, and the probe's REPORT (no grant) is
        # refused (-36) while any client owns it: wait for the holder row to go.
        end = time.monotonic() + 30 * k.SLOW
        while True:
            rc, text = k.mgmt(env, 'raft-rights-holder', c.ep(1), str(ino))
            assert rc == 0, text
            if 'owner none' in text:
                return
            assert time.monotonic() < end, f'{step}: the right was never given back: {text}'
            time.sleep(.05)

    for step, want in (('one', CS), ('two', CS)):
        surrendered(step)
        r = subprocess.run([str(helper), str(port), str(ino), str(k.MGMT), 'noid', step], env=env, capture_output=True,
                           text=True, timeout=60 * k.SLOW, **k.NO_COPY)
        alive(step)
        assert r.returncode == 0, f'{step}: probe rc {r.returncode}: {r.stdout.strip()} {r.stderr.strip()[-300:]}'
        look = k.Mount(c, 2, 'look-' + step, env=env)  # a fresh mount: what another client sees now
        size = os.stat(look.path / 'f').st_size
        assert size == want, f'{step}: another mount sees size {size}, want {want}'
        if step == 'one':
            data = (look.path / 'f').read_bytes()
            assert len(data) == CS and data[0] == 0x11 and data[1] == 0x51, f'one: bytes {len(data)} {data[:2]!r}'
    print('K240 report without id: one record published, a two-record extension refused whole, three members alive PASS')
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
