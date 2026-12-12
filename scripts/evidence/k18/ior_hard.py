#!/usr/bin/env python3
"""H-h (K18 fold/GC gate, K38 ior hard): real IOR hard mode through one or several mounts of one cluster, one host.

Each case is (ranks, clients): MEMBERS members and `clients` independent efs-fuse mounts, `ranks` MPI ranks on
this host (rank r uses mount r // ceil(ranks/clients) through a wrapper that rewrites IOR's -o path to that mount).
IOR hard geometry as the original gates (tests/live/gc_reclamation.py): one shared file, `-t 47008 -b 47008
-s SEGMENTS`, `--dataPacketType=timestamp -G=271828`. Phases:
  write         ior -w                       (exit 0, file size = 47008 x ranks x segments)
  cold verify   new mounts, ior -r -R        (IOR's own reread check, exit 0)
  restart       every member stopped and restarted in turn (the W54 restart control), new mount
  hardscan      tests/tools/hardscan.c, 8 threads: `DONE records=N bad=0 short=0`
  reclaim       unlink; every member's store holds no fragment of the file within --gc-deadline s
K18 acceptance (the old nine-host gate, 4 and 36 ranks): --cases 4:1,36:9. K38 `ior hard` rerun (O1, shared file
over two clients, no EIO): --cases 8:2 with --no-restart-scan.
Needs IOR and an MPI launcher: on the ORCD hosts IOR is $HOME/orcd/scratch/efs-io500/io500/bin/ior (shared home;
node9900 has OpenMPI 5.0.10rc2 at /usr/mpi/gcc/openmpi-5.0.10rc2.2605121430, fstor007 other versions that this
IOR may not link against); --ior and --mpivars override. (The run plan said `ior` is not installed: it is not
on PATH, but this build is there.)
Proves: no corrupt or short record after cold remount, restart and (K38) no EIO under real IOR hard on one host.
Does not prove: nine physical hosts or a fabric (K18's original shape), RDMA unless --rdma-dev/--rdma-ip are given.
Usage: ior_hard.py --work EMPTY_DIR [--cases 4:1,36:9] [--segments 3000] [--members 3] [--gc-deadline 900]
"""
import os, re, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402
from k33_daemons import fragments  # noqa: E402

HOME = Path(os.environ.get('HOME', '/'))
a = h.parse(__doc__, lambda p: [
    p.add_argument('--cases', default='4:1,36:9', help='ranks:clients,...'),
    p.add_argument('--segments', type=int, default=3000),
    p.add_argument('--members', type=int, default=3),
    p.add_argument('--gc-deadline', type=int, default=900),
    p.add_argument('--quota', default='16G', help='per-member quota (36 ranks x 3000 segments is 5 GB of stripes)'),
    p.add_argument('--no-restart-scan', action='store_true', help='skip the restart and hardscan phases (K38 O1)'),
    p.add_argument('--ior', default=str(HOME / 'orcd/scratch/efs-io500/io500/bin/ior')),
    p.add_argument('--mpivars', default='/usr/mpi/gcc/openmpi-5.0.10rc2.2605121430/bin/mpivars.sh')])
for p in (a.ior, a.mpivars):
    if not Path(p).exists():   # a missing tool is the host's, not the product's: NOTRUN, before any store is made
        print(f'VERDICT harness NOTRUN {p} missing: pass --ior / --mpivars (see the header)')
        sys.exit(3)
v = h.Verdicts()
env = h.base_env(a)
ids = list(range(1, a.members + 1))
c = h.cluster(a, 'k18', ids, env, )
SIG = 271828
REC = 47008


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=1800, **kw)


def mpirun(ranks, clients, mounts, phase_flags, path, log):
    root0 = str(mounts[0].path)
    per = -(-ranks // clients)
    wrapper = a.work / f'ior-wrapper-{ranks}-{clients}'
    wrapper.write_text(
        '#!/usr/bin/env python3\nimport os, sys\n'
        f'roots = {[str(m.path) for m in mounts]!r}\nargs = sys.argv[1:]\ni = args.index("-o") + 1\n'
        'rank = int(os.environ.get("OMPI_COMM_WORLD_RANK", os.environ.get("PMIX_RANK", "0")))\n'
        f'rel = os.path.relpath(args[i], {root0!r})\nargs[i] = os.path.join(roots[min(rank // {per}, len(roots) - 1)], rel)\n'
        f'os.execv({a.ior!r}, [{a.ior!r}] + args)\n')
    wrapper.chmod(0o700)
    ior = ['-a', 'POSIX', '--dataPacketType=timestamp', '-C', '-Q', '1', '-g', f'-G={SIG}', '-k', '-e', '-t', str(REC),
           '-b', str(REC), '-s', str(a.segments), '-o', str(path)]
    cmd = f'. {a.mpivars} && mpirun -np {ranks} --host localhost:{ranks} {wrapper} {" ".join(ior + phase_flags)}'
    r = run(['bash', '-c', cmd])
    log.write_text(r.stdout + r.stderr)
    return r.returncode


def mount_all(n, tag):
    return [h.Mount(c, ids[k % len(ids)], f'{tag}{k}') for k in range(n)]


def case(ranks, clients):
    why, t0 = [], time.time()
    name = f'ior-hard-{ranks}-{clients}'
    mounts = mount_all(clients, f'w{ranks}-')
    path = mounts[0].path / name
    rc = mpirun(ranks, clients, mounts, ['-w'], path, a.work / f'{name}-write.log')
    if rc:   # a refused launch wrote no file: report the launcher's own words, not the missing path
        for m in mounts:
            m.close()
        v.row('K18' if clients != 2 else 'K38', False, f'IOR hard {ranks} ranks over {clients} mounts: write rc={rc}: '
              + (a.work / f'{name}-write.log').read_text()[-600:].strip())
        return
    size = path.stat().st_size
    if size != REC * ranks * a.segments:
        why.append(f'write size={size} want {REC * ranks * a.segments}')
    for m in mounts:
        m.close()
    mounts = mount_all(clients, f'v{ranks}-')
    rc = mpirun(ranks, clients, mounts, ['-r', '-R'], mounts[0].path / name, a.work / f'{name}-verify.log')
    if rc:
        why.append(f'cold verify rc={rc} (see {name}-verify.log)')
    for m in mounts:
        m.close()
    if not a.no_restart_scan:
        for i in ids:
            c.stop(i)
            c.restart(i, quota=a.quota)
            c.wait_log(i, rf'raft-host: up raft_id=\d+ n={len(ids)} formed', timeout=120)
        mounts = mount_all(1, f's{ranks}-')
        r = run([str(a.work / 'hardscan'), str(mounts[0].path / name), str(ranks), str(a.segments), str(SIG), '8'])
        (a.work / f'{name}-hardscan.log').write_text(r.stdout + r.stderr)
        if f'DONE records={ranks * a.segments} bad=0 short=0' not in r.stdout:
            why.append(f'hardscan: {r.stdout.strip()[-160:]}')
    else:
        mounts = mount_all(1, f's{ranks}-')
    (mounts[0].path / name).unlink()
    end = time.time() + a.gc_deadline
    while sum(fragments(c.dir / f'n{i}') for i in ids) and time.time() < end:
        time.sleep(2)   # polls physical reclamation; the product's GC cadence is not touched
    left = sum(fragments(c.dir / f'n{i}') for i in ids)
    if left:
        why.append(f'{left} fragments still on the stores {a.gc_deadline} s after the unlink')
    for m in mounts:
        m.close()
    v.row('K18' if clients != 2 else 'K38', not why, f'IOR hard {ranks} ranks over {clients} mounts, {a.segments} segments '
          f'({ranks * a.segments} records, {REC * ranks * a.segments >> 20} MiB) in {time.time() - t0:.0f} s: write, cold verify'
          + ('' if a.no_restart_scan else ', restart, hardscan bad=0 short=0') + ', unlink reclaimed' + (f'; {why}' if why else ''))


def body():
    if not a.no_restart_scan:
        r = run(['cc', '-O2', '-pthread', str(h.ROOT / 'tests/tools/hardscan.c'), '-o', str(a.work / 'hardscan')])
        assert r.returncode == 0, r.stderr
    h.form(c, ids, quota=a.quota)
    for spec in a.cases.split(','):
        ranks, clients = map(int, spec.split(':'))
        case(ranks, clients)


sys.exit(h.main(body, v, [c]))
