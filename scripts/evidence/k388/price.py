#!/usr/bin/env python3
# K388: the price of no FUSE_ASYNC_DIO. One mount, fio libaio O_DIRECT; run from a tree built as is and from one with
# aiooff.py applied. A file per job, 10 s each cell. K388_CELLS=sync: psync arms, buffered and O_DIRECT, and libaio at
# depth 1, instead of the depth-16 cells;
# K388_CELLS=pairs: the depth-16 cells and the three synchronous O_DIRECT reads that came out lower in two runs; sync3: those three alone; one4: the 4-job
# random read alone. Metadata leaders are placed on members 1 (group 0) and 3 (group 2). "new" extends a new file; the others work inside a written one.
import json, os, shutil, subprocess
from pathlib import Path
src = Path(__file__).with_name('anchor.py').read_text()
ns = {'__file__': str(Path(__file__).with_name('anchor.py'))}
exec(src[:src.index('try:\n    for i in (1, 2, 3):')], ns)
c, work, env, Mount = (ns[k] for k in ('c', 'work', 'env', 'Mount'))
mounts = []


def fio(d, rw, bs, depth, jobs, size='512m', engine='libaio', direct=1):
    out = subprocess.run(['fio', '--name=p', f'--directory={d}', f'--rw={rw}', f'--bs={bs}', f'--iodepth={depth}',
                          f'--numjobs={jobs}', f'--size={size}', f'--ioengine={engine}', f'--direct={direct}', '--thread',
                          '--group_reporting', '--time_based', '--runtime=10', '--output-format=json',
                          '--filename_format=$jobnum.' + ('new.' if size == '2g' else '') + 'dat'],
                         capture_output=True, text=True, timeout=200)
    if out.returncode:
        raise SystemExit('fio: ' + (out.stderr or out.stdout)[-400:])
    job = json.loads(out.stdout[out.stdout.index('{'):])['jobs'][0]
    side = job['read' if 'read' in rw else 'write']
    return side['bw'] / 1024, side['iops'], job['error']


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='16G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for g, to in zip((0, 2), (1, 3)):
        ns['k33_daemons'].place_leaders(c, to, groups=(g,))
    mounts = [Mount(c, 1, 'a-1', env=env)]
    d = mounts[0].path
    subprocess.run(['fio', '--name=p', f'--directory={d}', '--rw=write', '--bs=1m', '--numjobs=4', '--size=512m',
                    '--ioengine=psync', '--end_fsync=1', '--filename_format=$jobnum.dat'],
                   check=True, stdout=subprocess.DEVNULL, timeout=200)
    for rw, bs in (('write', '1m'), ('randwrite', '4k'), ('read', '1m'), ('randread', '4k')):
        for depth, jobs in ((16, 1), (16, 4)):
            if os.environ.get('K388_CELLS') not in ('sync', 'sync3', 'one4'):
                mib, iops, err = fio(d, rw, bs, depth, jobs)
                print(f'CELL price {rw} bs={bs} depth={depth} jobs={jobs}: {mib:.0f} MiB/s {iops:.0f} IOPS err={err}', flush=True)
    if os.environ.get('K388_CELLS') == 'sync':  # one request at a time either way: controls, and the 4-job gain
        for direct in (0, 1):
            for rw, bs in (('write', '1m'), ('randwrite', '4k'), ('read', '1m'), ('randread', '4k')):
                for jobs in (1, 4):
                    mib, iops, err = fio(d, rw, bs, 1, jobs, engine='psync', direct=direct)
                    print(f'CELL price psync direct={direct} {rw} bs={bs} jobs={jobs}: {mib:.0f} MiB/s {iops:.0f} IOPS '
                          f'err={err}', flush=True)
        for rw in ('write', 'read'):
            mib, iops, err = fio(d, rw, '1m', 1, 4)
            print(f'CELL price libaio direct=1 {rw} bs=1m depth=1 jobs=4: {mib:.0f} MiB/s err={err}', flush=True)
    if os.environ.get('K388_CELLS') in ('pairs', 'sync3', 'one4'):
        cells = (('read', '1m', 1), ('randread', '4k', 1), ('randread', '4k', 4))
        for rw, bs, jobs in cells[2:] if os.environ['K388_CELLS'] == 'one4' else cells:
            mib, iops, err = fio(d, rw, bs, 1, jobs, engine='psync')
            print(f'CELL price psync direct=1 {rw} bs={bs} jobs={jobs}: {mib:.0f} MiB/s {iops:.0f} IOPS err={err}', flush=True)
    print(f'CELL placement {c.leader_placement(1)}', flush=True)
finally:
    for m in mounts:
        m.closing = True
        try:
            m.close()
        except Exception as e:
            print('close', e)
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
