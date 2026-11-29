#!/usr/bin/env python3
"""T8: per-phase seconds and sync calls of the K110 and query-delta tests, N copies at once under a disk load.

Linux with fio, in a built tree (`make -j16 all tests/test_query_delta tests/faults/efsd`):
  python3 scripts/evidence/t8/measure.py --out EMPTY_DIR LABEL:KIND:SOURCE[:skip] ...
KIND is k110 or query; SOURCE is a version of that test (any path; it is run from tests/ of this tree);
`skip` makes fsync/fdatasync return 0 without syncing: cost split of the query test only (in the K110
test it would also swallow the test's own os.fsync, which then never reaches FUSE). Load: fio 4 KiB random writes with
an fsync after each, --load jobs (0 = none), on the filesystem of --out. Per label: wall time of every
copy, then per phase the median seconds, sync calls and seconds spent inside them. A copy that exits
nonzero fails the run. EFS daemons inherit the sync logger, so their calls are counted with the test's.
"""
import argparse, os, re, shutil, statistics, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
K110 = [(r'c\.start\(1\)$', 'start'), (r'place_leaders\(c', 'leaders'), (r'a = Mount\(', 'mount'),
        (r"data = payload\('W'", 'write-W'), (r'wait_barrier\(c, \(1, 2, 3\)\)', 'barrier-W'),
        (r'for i in \(3, 2\):', 'restarts-W'), (r'old = a\.logp', 'fsync-check'),
        (r'c\.stop\(3, sig=signal\.SIGKILL\)$', 'write-X'), (r'c\.restart\(3\)$', 'restart-3'),
        (r'wait_barrier\(c, \(1, 2\)\)', 'barrier-X'), (r'c\.stop\(2, sig=signal\.SIGKILL\)$', 'restart-2'),
        (r'c\.stop_all\(\)$', 'teardown')]
QUERY = [(r'CHECK\(!efs_meta_apply_init', 'fixture'), (r'struct efs_kv_lsm_snapshot \*source=NULL;', 'initial-catalog'),
         (r'const unsigned counts\[\]', 'file-rounds'), (r'if\(old && getenv\("EFS_QUERY_DELTA_LANES"\)\)', 'lanes'),
         (r'for\(unsigned phase=0;old && phase<2;phase\+\+\)', 'insert-delete'), (r'if\(old\)\{$', 'subtree'),
         (r'efs_ino_t dirs\[1025\];', 'dirs-seed'), (r'for\(unsigned round=0;old && round<3;round\+\+\)\{', 'dir-rounds'),
         (r'efs_query_catalog_free\(old\);efs_kv_lsm_close', 'cleanup'), (r'printf\("query large delta', 'end')]


def instrument(kind, text):
    out = []
    if kind == 'query':
        out.append('#include <time.h>\n#include <stdio.h>\nstatic void phase(const char *n){struct timespec t;'
                   'clock_gettime(CLOCK_MONOTONIC,&t);fprintf(stderr,"PHASE %s %.6f\\n",n,t.tv_sec+t.tv_nsec/1e9);}')
    for line in text.split('\n'):
        for pat, name in K110 if kind == 'k110' else QUERY:
            if re.match(r'\s*' + pat, line):
                pad = line[:len(line) - len(line.lstrip())]
                out.append(pad + (f"print('PHASE {name} %.6f' % time.monotonic(), flush=True)" if kind == 'k110'
                                  else f'phase("{name}");'))
        out.append(line)
    if kind == 'k110':
        out.append("print('PHASE end %.6f' % time.monotonic(), flush=True)")
    return '\n'.join(out)


def phases(log, synclog):
    marks = sorted(((f[1], float(f[2])) for f in (x.split() for x in log.read_text(errors='replace').splitlines())
                    if len(f) == 3 and f[0] == 'PHASE'), key=lambda m: m[1])
    syncs = [(float(f[0]), float(f[1]), f[3]) for f in
             (x.split() for x in (synclog.read_text().splitlines() if synclog.exists() else []))]
    got = {}
    for (name, a), (_, b) in zip(marks, marks[1:]):
        hit = [s for s in syncs if a <= s[0] < b]
        row = got.setdefault(name, [0.0, 0, 0, 0.0])
        row[0] += b - a
        row[1] += sum(1 for s in hit if s[2] == 'fsync')
        row[2] += sum(1 for s in hit if s[2] == 'fdatasync')
        row[3] += sum(s[1] for s in hit) / 1000
    return got


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--copies', type=int, default=8)
    p.add_argument('--reps', type=int, default=3)
    p.add_argument('--load', type=int, default=4)
    p.add_argument('variants', nargs='+')
    a = p.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    so = out / 'fsynclog.so'
    subprocess.run(['cc', '-O2', '-shared', '-fPIC', '-o', str(so),
                    str(ROOT / 'scripts/evidence/t8/fsynclog.c'), '-ldl'], check=True)
    runs, copies = [], []
    for spec in a.variants:
        label, kind, source, *skip = spec.split(':')
        text = instrument(kind, Path(source).read_text())
        if kind == 'k110':
            script = ROOT / 'tests' / f'_t8_{label}.py'
            script.write_text(text)
            copies.append(script)
            argv, extra = [sys.executable, str(script)], {}
        else:   # build with the Makefile's own flags, then put the tree's source back
            src = ROOT / 'tests/test_query_delta.c'
            keep = src.read_text()
            try:
                src.write_text(text)
                (ROOT / 'tests/test_query_delta.o').unlink(missing_ok=True)
                subprocess.run(['make', '-s', 'tests/test_query_delta'], cwd=ROOT, check=True)
                shutil.copy2(ROOT / 'tests/test_query_delta', out / f'bin-{label}')
            finally:
                src.write_text(keep)
                (ROOT / 'tests/test_query_delta.o').unlink(missing_ok=True)
            argv, extra = [str(out / f'bin-{label}')], {'EFS_QUERY_DELTA_DIRS': '1'}
        if skip:
            extra['FSYNC_SKIP'] = '1'
        runs.append((label, argv, extra))
    load = None
    if a.load:
        (out / 'load').mkdir(exist_ok=True)
        load = subprocess.Popen(['fio', '--name=load', f'--directory={out / "load"}', '--rw=randwrite', '--bs=4k',
                                 '--size=1G', f'--numjobs={a.load}', '--thread', '--fsync=1', '--ioengine=psync',
                                 '--time_based', '--runtime=3600', f'--output={out / "fio.txt"}'])
        time.sleep(10)   # the load's files are laid out and its writes running before the first copy starts
        assert load.poll() is None, 'the disk load did not start'
    failed = 0
    try:
        for label, argv, extra in runs:
            walls, tables = [], []
            for rep in range(a.reps):
                live = {}
                for n in range(a.copies):
                    tag = f'{label}-{rep}-{n}'
                    tmp = out / 'tmp' / tag
                    tmp.mkdir(parents=True)
                    env = dict(os.environ, TMPDIR=str(tmp), FSYNC_LOG=str(out / f'{tag}.fsync'),
                               LD_PRELOAD=str(so), **extra)
                    log = (out / f'{tag}.log').open('w')
                    live[subprocess.Popen(argv, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)] = \
                        (tag, tmp, time.monotonic(), log)
                while live:
                    pid, status = os.wait()
                    done = time.monotonic()
                    proc = next((x for x in live if x.pid == pid), None)
                    if proc is None:
                        assert load is None or pid != load.pid, 'the disk load ended early'
                        continue
                    tag, tmp, start, log = live.pop(proc)
                    log.close()
                    proc.returncode = os.waitstatus_to_exitcode(status)
                    if proc.returncode:
                        failed += 1
                        print(f'{tag}: exit {proc.returncode}', flush=True)
                    else:
                        walls.append(done - start)
                        tables.append(phases(out / f'{tag}.log', out / f'{tag}.fsync'))
                        shutil.rmtree(tmp)
            if not walls:
                continue
            w = sorted(walls)
            print(f'== {label}: {len(w)} copies ok, wall s min {w[0]:.2f} median {statistics.median(w):.2f} '
                  f'max {w[-1]:.2f}', flush=True)
            print(f'   {"phase":16}{"s":>8}{"max s":>8}{"fsync":>8}{"fdatasync":>10}{"in-sync s":>10}')
            for name in tables[0]:
                rows = [t[name] for t in tables if name in t]
                m = [statistics.median(r[i] for r in rows) for i in range(4)]
                print(f'   {name:16}{m[0]:8.2f}{max(r[0] for r in rows):8.2f}{m[1]:8.0f}{m[2]:10.0f}{m[3]:10.2f}')
    finally:
        for script in copies:
            script.unlink()
        if load:
            load.terminate()
            load.wait()
            shutil.rmtree(out / 'load', ignore_errors=True)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
