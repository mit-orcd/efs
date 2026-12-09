#!/usr/bin/env python3
"""K267: member cost per served fragment. usage: drive.py TREE WORK [GIB]

TREE is built (`make all efsd`); probe.py first for the per-phase counters, unpatched for the plain CPU numbers.
WORK must be on a disk, not tmpfs. Four private members (2+1), 14 storage roots each, one mount on member 1.
One GIB file and eight GIB/8 files are written once; each is read `cold` (members restarted: efsd's fragment
location cache is empty; the kernel's dentry/inode cache is NOT dropped, no root) and `warm` (read again).
The client is remounted before every read, fragment I/O is O_DIRECT. Env: EFS_TRANSPORT (tcp),
K267_HOST (address the members listen on, for rdma), K267_MOUNTS (directory for mount points), K267_READERS (only that reader count: 1 or 8), K267_LEADERS (members to pin the leaders of groups 0 and 2 to, e.g. 2,3), EFS_EVIDENCE_PORTS, K267_PERF (perf record the warm reads)."""
import os, struct, subprocess, sys, time
from pathlib import Path

PHASES = 'open alloc pread copy1 copy2 close verify store send get empty'.split()
ROOTS, NODES, TICK = 14, (1, 2, 3, 4), os.sysconf('SC_CLK_TCK')


def cpu(pid):
    f = Path('/proc/%d/stat' % pid).read_text().rsplit(')', 1)[1].split()
    return int(f[11]) / TICK, int(f[12]) / TICK  # utime, stime


def counters(work, pid):
    p = work / ('k267.%d' % pid)
    if not p.exists():
        return None
    return struct.unpack('%dQ' % (3 * len(PHASES) + 2), p.read_bytes())


def main(tree, work, gib):
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons
    from k33_daemons import Cluster, Mount
    work.mkdir(parents=True)
    wrap = work / 'efsd-roots'
    wrap.write_text('#!/bin/bash\n# the store directory becomes %d roots under it\na=()\nfor x in "$@"; do\n'
                    '  if [ -d "$x" ]; then x=$(printf "$x/r%%02d," $(seq 0 %d)); x=${x%%,}; fi\n  a+=("$x")\ndone\n'
                    'exec %s "${a[@]}"\n' % (ROOTS, ROOTS - 1, tree / 'efsd'))
    wrap.chmod(0o755)
    k33_daemons.EFSD = wrap
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    env['K267_DIR'] = str(work)
    host = os.environ.get('K267_HOST')
    c = Cluster(work, 'c', list(NODES), env, **({'hosts': {i: host for i in NODES}} if host else {}))
    n = [0]

    def mount():
        n[0] += 1
        out = os.environ.get('K267_MOUNTS')  # mount points away from the stores
        return Mount(c, 1, 'm%d' % n[0], path_name=str(Path(out) / ('m%d' % n[0])) if out else None)

    def formed():
        for i in NODES:
            c.wait_log(i, r'raft-host: up ')

    try:
        c.start(1, quota='60G')
        for i in NODES[1:]:
            c.start(i, join=1, quota='60G')
        for i in NODES:
            c.wait_log(i, r'raft-host: formed: 4 members', timeout=60)
        m = mount()
        sets = {1: ['one'], 8: ['f%d' % k for k in range(8)]}
        if os.environ.get('K267_READERS'):
            sets = {int(os.environ['K267_READERS']): sets[int(os.environ['K267_READERS'])]}
        for readers, names in sets.items():
            mib = gib * 1024 // len(names)
            for name in names:
                subprocess.run(['dd', 'if=/dev/urandom', 'of=%s' % (m.path / name), 'bs=1M', 'count=%d' % mib,
                                'iflag=fullblock', 'conv=fsync', 'status=none'], check=True)
        m.close()
        time.sleep(5)
        before = [cpu(c.procs[i].pid) for i in NODES]
        time.sleep(10)
        idle = sum(sum(cpu(c.procs[i].pid)) - sum(b) for i, b in zip(NODES, before)) / 10
        print('idle member CPU %.3f s/s (all four)' % idle)
        for readers, names in sets.items():
            for state in ('cold', 'warm'):
                if state == 'cold':
                    for i in NODES:
                        c.stop(i)
                    for i in NODES:
                        c.restart(i, quota='60G')
                    formed()
                if os.environ.get('K267_LEADERS'):
                    for group, member in zip((0, 2), os.environ['K267_LEADERS'].split(',')):
                        k33_daemons.place_leaders(c, int(member), groups=(group,))
                m = mount()
                time.sleep(3)
                pids = [c.procs[i].pid for i in NODES]
                b_cpu, b_k = [cpu(p) for p in pids], [counters(work, p) for p in pids]
                perf = None
                if os.environ.get('K267_PERF') and state == 'warm':
                    data = work / ('perf%d.data' % readers)
                    perf = subprocess.Popen(['perf', 'record', '-q', '-g', '-F', '499', '-o', str(data), '-p',
                                             ','.join(map(str, pids))])
                    time.sleep(1)
                print('leaders readers=%d %s %s mount-member=1' % (readers, state, sorted(c.leader_placement(1).items())))
                t = time.time()
                kids = [subprocess.Popen(['dd', 'if=%s' % (m.path / x), 'of=/dev/null', 'bs=1M', 'status=none']) for x in names]
                assert all(k.wait() == 0 for k in kids)
                el = time.time() - t
                a_cpu, a_k = [cpu(p) for p in pids], [counters(work, p) for p in pids]
                if perf:
                    perf.send_signal(2)
                    perf.wait()
                    for sort in ('dso', 'sym'):
                        out = subprocess.run(['perf', 'report', '-i', str(data), '--no-children', '-g', 'none', '--sort', sort],
                                             capture_output=True, text=True).stdout
                        print('\n-- perf readers=%d by %s' % (readers, sort))
                        print('\n'.join([x for x in out.splitlines() if '%' in x][:40]))
                    for sym in ('native_queued_spin_lock_slowpath', 'recv_poll', 'mlx5_poll_cq', '_raw_spin'):
                        out = subprocess.run(['perf', 'report', '-i', str(data), '--children', '--sort', 'sym', '-g',
                                              'none'], capture_output=True, text=True).stdout
                        print('children', sym, [x.split()[0] for x in out.splitlines() if sym in x][:3])
                m.close()
                report(readers, state, gib, el, idle, b_cpu, a_cpu, b_k, a_k)
        print('load', os.getloadavg())
    finally:
        c.stop_all()


def report(readers, state, gib, el, idle, b_cpu, a_cpu, b_k, a_k):
    u = sum(a[0] - b[0] for a, b in zip(a_cpu, b_cpu))
    s = sum(a[1] - b[1] for a, b in zip(a_cpu, b_cpu))
    print('\n== readers=%d %s: %d GiB in %.1f s = %.2f GiB/s' % (readers, state, gib, el, gib / el))
    print('member CPU (4 efsd): user %.2f s sys %.2f s; minus idle %.2f s = %.3f CPU s/GiB served'
          % (u, s, u + s - idle * el, (u + s - idle * el) / gib))
    print('per member total s:', ' '.join('%.2f' % (sum(a) - sum(b)) for a, b in zip(a_cpu, b_cpu)))
    if a_k[0] is None:
        return
    d = [sum(a[j] - b[j] for a, b in zip(a_k, b_k)) for j in range(len(a_k[0]))]
    k, gets = len(PHASES), d[PHASES.index('get')]
    served = gets * 65536 / 2**30
    print('GETs %d (%.2f GiB of 64 KiB payload); open misses %.3f/GET; voluntary ctx switches %.2f/GET'
          % (gets, served, d[3 * k] / gets, d[3 * k + 1] / gets))
    print('%-8s %9s %10s %10s %12s' % ('phase', 'calls/GET', 'CPU us/GET', 'wall us/GET', 'CPU s/GiB'))
    for j, name in enumerate(PHASES):
        print('%-8s %9.2f %10.2f %10.2f %12.4f' % (name, d[j] / gets, d[k + j] / 1000 / gets,
                                                   d[2 * k + j] / 1000 / gets, d[k + j] / 1e9 / served))
    v = PHASES.index('verify')
    print('BLAKE3 via efs_frag_verify: %.2f GiB per CPU second' % (d[v] * 65536 / 2**30 / (d[k + v] / 1e9)))


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), int(sys.argv[3]) if len(sys.argv) > 3 else 10)
