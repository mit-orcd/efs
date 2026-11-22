#!/usr/bin/env python3
"""H-a (K12, W58): an O_EXCL create whose reply is lost must succeed once, never answer EEXIST.

3 members on one host (tests/k33_daemons.py). Each repetition mounts a fresh EFS_FAULTS client with
EFS_FAULT_CREATE_RETRY_FILE set; the hook (src/client/inode_rpc.c, rpc_fault_create_reply) acts on the name
`w58-live-retry` and is one-shot per client process: stage 0 loses the CREATE reply, stage 1 answers BUSY,
stage 2 lets the committed reply through. The client resends the same operation identity, so the server
must answer from its duplicate record (the file it already created), not EEXIST.
Per repetition: open(O_CREAT|O_EXCL) returns a descriptor; the mount log shows stages 0, 1, 2 with
`identical=1`; the directory holds exactly one `w58-live-retry`; a second O_EXCL create is EEXIST (control);
a cold mount through another member reads the written bytes from the same inode.
Needs an EFS_FAULTS client: `make EFS_FAULTS=1 efs-fuse` (own_runs.sh passes that tree as FAULTS).
Proves: the lost-reply retry of an exclusive create on a live 3-member cluster, TCP or RDMA.
Does not prove: the historical W58 trigger (never isolated); a reply lost by a real network; creates by
several clients of one name at once (tests/live/exclusive_create_visibility.py covers the two-process race).
Usage: create_lost_reply.py --work EMPTY_DIR [--reps 5] [--rdma-dev HCA --rdma-ip IP]
"""
import errno, os, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402

a = h.parse(__doc__, lambda p: p.add_argument('--reps', type=int, default=5))
v = h.Verdicts()
env = h.base_env(a)
c = h.cluster(a, 'k12', [1, 2, 3], env)
NAME = 'w58-live-retry'


def body():
    h.form(c)
    marker = a.work / 'create-retry.marker'
    marker.write_text('')
    bad = []
    for r in range(a.reps):
        m = h.Mount(c, 1 + r % 3, f'w{r}', env=dict(env, EFS_FAULT_CREATE_RETRY_FILE=str(marker)))
        d = m.path / f'r{r}'
        d.mkdir()
        why = []
        try:
            fd = os.open(d / NAME, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            os.write(fd, b'k12-%d' % r)
            os.close(fd)
        except OSError as e:
            why.append(f'create errno={errno.errorcode.get(e.errno, e.errno)}')
        stages = re.findall(r'test-create-retry: stage=(\d) .* identical=1', m.text())
        if stages != ['0', '1', '2']:
            why.append(f'stages={stages} (want 0,1,2: the hook did not fire as designed)')
        if sorted(os.listdir(d)) != [NAME]:
            why.append(f'listing={sorted(os.listdir(d))}')
        try:
            os.close(os.open(d / NAME, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            why.append('second O_EXCL create succeeded')
        except OSError as e:
            if e.errno != errno.EEXIST:
                why.append(f'second create errno={e.errno}')
        ino = os.stat(d / NAME).st_ino if not why else 0
        m.close()
        cold = h.Mount(c, 1 + (r + 1) % 3, f'c{r}')
        try:
            if (cold.path / f'r{r}' / NAME).read_bytes() != b'k12-%d' % r:
                why.append('cold read differs')
            elif os.stat(cold.path / f'r{r}' / NAME).st_ino != ino:
                why.append('cold inode differs')
        except OSError as e:
            why.append(f'cold read errno={e.errno}')
        cold.close()
        print(f'rep {r}: {"ok" if not why else why}', flush=True)
        bad += why
    v.row('K12', not bad, f'{a.reps} lost-reply O_EXCL creates' + (f'; {bad[:3]}' if bad else ': one file each, no EEXIST, cold read exact'))


sys.exit(h.main(body, v, [c]))
