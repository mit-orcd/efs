#!/usr/bin/env python3
"""K473's load on one mount while one of three members is killed (SIGKILL), left out 40 s and started again.

The third role, "nopause", kills nothing: one writer rewrites one 128 KiB part without a pause, four readers beside
it, 60 s; it then counts the client log lines of K531's state.

Run from a built tree root (make, tests/faults/efsd): killed_member.py LOAD leader|follower|nopause, with LOAD the compiled
k473_load.c and EFS_STORE_ROOT set. Member 3 is killed; "leader" means it leads both Raft groups, "follower" neither.
Prints the load's JSON (reads, reads while the member was gone, errno, wrong bytes, longest read). NOTRUN if no read
met the killed member. It does not judge: compare the fix with devel."""
import json, os, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, 'tests')
import k33_daemons as k  # noqa: E402

load, role = sys.argv[1], sys.argv[2]
work = Path(tempfile.mkdtemp(prefix='efs-k473-kill-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
start = lambda i: c.start(i, join=None if i == 1 else 1, quota='16G')
full = lambda: c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
p = None
try:
    for i in (1, 2, 3):
        start(i)
    full()
    k.place_leaders(c, 3 if role == 'leader' else 1, groups=(0, 2), timeout=15)
    f = k.Mount(c, 1, 'mnt').path / 'f'
    f.write_bytes(bytes(1 << 20))
    if role == 'nopause':
        mount_log = c.mount_logs[-1]
        e = {x: v for x, v in env.items() if x not in ('K473_BYTES', 'K473_PAUSE_US')}
        p = subprocess.Popen([load, '60'] + [str(f)] * 5, stdout=subprocess.PIPE, text=True, env=dict(e, K473_CHECK='1'))
        print(p.communicate(timeout=600)[0].strip(), flush=True)
        raise SystemExit(0)
    p = subprocess.Popen([load, '120', str(f), str(f)], stdout=subprocess.PIPE, text=True,
                         env=dict(env, K473_CHECK='1', K473_BYTES=str(1 << 20), K473_PAUSE_US='10000'))
    time.sleep(10)
    p.send_signal(signal.SIGUSR1)
    c.expected.add(3)
    c.stop(3, signal.SIGKILL)
    t = time.time()
    time.sleep(40)
    start(3)
    full()
    p.send_signal(signal.SIGUSR2)
    print(f'member 3 ({role}) killed, all three serve again after {time.time() - t:.0f} s', flush=True)
    assert p.poll() is None, 'the load ended before the member was back'
    out = p.communicate(timeout=600)[0]
    print(out.strip())
    if not json.loads(out)['readers'][0]['gone_reads']:
        print('NOTRUN: no read met the killed member')
finally:
    if p and p.poll() is None:
        p.kill()
        p.wait()
    try:
        c.stop_all()  # an unmount that fails is part of K531's state, printed below
    finally:
        if role == 'nopause' and c.mount_logs:
            log = Path(c.mount_logs[-1]).read_text(errors='replace')
            print('LINES ' + ' '.join(f'{n}={log.count(t)}' for n, t in (
                ('read_eio', 'reply-eio call=ll_read'), ('close_eio', 'reply-eio call=ll_flush'),
                ('fsync_eio', 'reply-eio call=ll_fsync'), ('append_held', 'append-held'),
                ('data_loss', 'UNMOUNT DATA LOSS'))), flush=True)
        print(f'work {work}')
