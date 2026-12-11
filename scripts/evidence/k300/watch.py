#!/usr/bin/env python3
"""K300: run candidate 3's k21-seven-clients command N times and watch the two slow tests.

Per run: runs scripts/evidence/k21/seven_clients.py from --tree unchanged (with hook/ on PYTHONPATH for per-syscall
timing), records each mount's wall time of dir_many_files and names_crazy_dirs, both metadata leaders and the load,
and when one of the two passes half its limit takes two dumps 2 s apart: thread stacks (gdb) of the test process,
that mount's efs-fuse and the three members, the mount's FUSE waiting count and the HCA counters. One dump pair per
test name per run (gdb pauses the members, so a dumped run is marked in its row).

Usage: watch.py --tree BUILT_TREE --root RUNDIR --name SERIES --runs N [--rdma-dev mlx5_0 --rdma-ip IP]
                [--stop-after-reds K] [--keep-logs] [--no-dumps] [--force-leaders]
Second pass: set EFS_RPC_PROF=1 EFS_OPID_TRACE=1 in the environment (inherited by members and mounts).
Output: RUNDIR/SERIES.jsonl (one line per run) and RUNDIR/SERIES/<run>/ with call logs, dumps and, for a red run,
the member and mount logs. Stores are deleted after each run.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, threading, time
from pathlib import Path

LIMIT = {'dir_many_files': 75, 'names_crazy_dirs': 30}
p = argparse.ArgumentParser()
p.add_argument('--tree', type=Path, required=True)
p.add_argument('--root', type=Path, required=True)
p.add_argument('--name', required=True)
p.add_argument('--runs', type=int, required=True)
p.add_argument('--rdma-dev')
p.add_argument('--rdma-ip')
p.add_argument('--stop-after-reds', type=int, default=0)
p.add_argument('--no-dumps', action='store_true', help='no gdb dumps: nothing stops the members during the run')
p.add_argument('--force-leaders', action='store_true',
               help='odd runs: one member leads both groups; even runs: two members (placed_seven_clients.py)')
p.add_argument('--keep-logs', action='store_true', help='keep member and mount logs of green runs too')
a = p.parse_args()
HOOK = Path(__file__).resolve().parent / 'hook'


def procs():
    for d in glob.glob('/proc/[0-9]*'):
        try:
            argv = Path(d, 'cmdline').read_bytes().decode(errors='replace').split('\0')
            if os.stat(d).st_uid == os.getuid():
                yield int(d[6:]), argv
        except OSError:
            pass


def members(stores):
    """{n1: (pid, endpoint)} of this run's daemons."""
    out = {}
    for pid, argv in procs():
        if argv and argv[0].endswith('/efsd'):
            store = next((x for x in argv if x.startswith(str(stores))), None)
            if store:
                ep = argv[argv.index('--listen') + 1] if '--listen' in argv else argv[1]
                out[Path(store).name] = (pid, ep)
    return out


def leaders(stores):
    m = members(stores)
    if 'n1' not in m:
        return None
    try:
        out = subprocess.run([str(a.tree / 'efs-mgmt'), 'status', m['n1'][1]], capture_output=True, text=True,
                             timeout=10, env=ENV).stdout
    except subprocess.TimeoutExpired:
        return 'status timeout'
    led = {}
    for nid, rest in re.findall(r'^\s+node (\d+): leads (.*)$', out, re.M):
        for g in re.findall(r'group (\d+) \(term (\d+)\)', rest):
            led[f'g{g[0]}'] = f'node{nid}/t{g[1]}'
    return led or None


def fuse_waiting(mount):
    for line in open('/proc/self/mountinfo'):
        f = line.split()
        if f[4].endswith(f'/.m/k21/{mount}') and f[4].startswith(str(RUN)):
            try:
                return Path('/sys/fs/fuse/connections', f[2].split(':')[1], 'waiting').read_text().strip()
            except OSError as e:
                return str(e)
    return 'not mounted'


def hca():
    out = {}
    for d in ('counters', 'hw_counters'):
        for f in glob.glob(f'/sys/class/infiniband/{a.rdma_dev}/ports/1/{d}/*'):
            try:
                out[Path(f).name] = int(Path(f).read_text())
            except (OSError, ValueError):
                pass
    return out


def stacks(pid, path):
    head = []
    for t in glob.glob(f'/proc/{pid}/task/*'):
        try:
            head.append(f'task {Path(t).name} syscall {Path(t, "syscall").read_text().strip()}')
        except OSError:
            pass
    with open(path, 'w') as f:
        f.write('\n'.join(head[:400]) + '\n')
        f.flush()
        try:
            subprocess.run(['gdb', '-batch', '-nx', '-p', str(pid), '-ex', 'set pagination off',
                            '-ex', 'thread apply all bt'], stdout=f, stderr=subprocess.STDOUT, timeout=60)
        except subprocess.TimeoutExpired:
            f.write('gdb timeout\n')


def dump(out, tag, mount, test_pid, stores):
    fuse = next((pid for pid, argv in procs() if argv[0].endswith('/efs-fuse')
                 and any(x.startswith(str(RUN)) and x.endswith(f'/{mount}') for x in argv)), None)
    for n in (1, 2):
        d = out / f'dump.{tag}.{n}'
        d.mkdir()
        info = {'t': time.time(), 'waiting': fuse_waiting(mount), 'hca': hca() if a.rdma_dev else None,
                'load': os.getloadavg(), 'leaders': leaders(stores)}
        (d / 'info.json').write_text(json.dumps(info))
        targets = {'test': test_pid, 'fuse': fuse, **{k: v[0] for k, v in members(stores).items()}}
        ts = [threading.Thread(target=stacks, args=(pid, d / f'{k}.txt')) for k, pid in targets.items() if pid]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        if n == 1:
            time.sleep(2)


series = a.root / a.name
series.mkdir(parents=True)
reds = 0
for run in range(1, a.runs + 1):
    out = series / f'{run:02d}'
    out.mkdir()
    RUN = a.root / 'work' / f'{a.name}-{run:02d}'
    stores = a.root / 'stores' / f'{a.name}-{run:02d}'
    RUN.mkdir(parents=True)
    stores.mkdir(parents=True)
    ENV = dict(os.environ, EFS_TRANSPORT='rdma' if a.rdma_dev else 'tcp', EFS_STORE_ROOT=str(stores),
               EFS_K300_OUT=str(out), PYTHONPATH=str(HOOK))
    cmd = [sys.executable, 'scripts/evidence/k21/seven_clients.py', '--work', str(RUN)]
    if a.rdma_dev:
        ENV['EFS_RDMA_DEV'] = a.rdma_dev
        cmd += ['--rdma-dev', a.rdma_dev, '--rdma-ip', a.rdma_ip]
    if a.force_leaders:
        one = (run // 2) % 3 + 1
        ENV['K300_PLACE'] = f'{one},{one}' if run % 2 else f'{one},{one % 3 + 1}'
        cmd[1] = str(HOOK.parent / 'placed_seven_clients.py')
    row = {'forced': ENV.get('K300_PLACE') if a.force_leaders else None, 'run': run, 'start': time.strftime('%FT%TZ', time.gmtime()), 'load_before': os.getloadavg(),
           'leaders': [], 'load': [], 'tests': {}, 'dumps': []}
    suite = subprocess.Popen(cmd, cwd=a.tree, env=ENV, stdout=open(out / 'harness.out', 'w'),
                             stderr=subprocess.STDOUT)
    seen, dumpers, dumped, tick = {}, [], set(), 0.0
    t0 = time.monotonic()
    while suite.poll() is None:
        now = time.monotonic()
        for f in out.glob('*.calls'):
            key = f.name[:-len('.calls')]
            if key not in seen:
                head = f.read_text().split('\n', 1)[0].split()
                if len(head) == 3:
                    seen[key] = {'pid': int(head[1]), 'start': float(head[2]), 'end': None}
        for key, s in seen.items():
            if s['end'] is not None:
                continue
            try:
                state = Path(f'/proc/{s["pid"]}/stat').read_text().rsplit(')', 1)[1].split()[0]
            except OSError:
                state = 'Z'
            mount, test = key.split('.')
            if state in 'ZX':
                s['end'] = now
            elif not a.no_dumps and now - s['start'] > LIMIT[test] / 2 and test not in dumped:
                dumped.add(test)
                row['dumps'].append({'test': test, 'mount': mount, 'at_s': round(now - s['start'], 1)})
                th = threading.Thread(target=dump, args=(out, f'{test}.{mount}', mount, s['pid'], stores))
                th.start()
                dumpers.append(th)
        if now - tick > 10:
            tick = now
            row['load'].append(round(os.getloadavg()[0], 1))
            led = leaders(stores) if seen or not a.force_leaders else None
            if led and (not row['leaders'] or row['leaders'][-1][1] != led):
                row['leaders'].append((round(now - t0), led))
        time.sleep(0.1)
    for th in dumpers:
        th.join()
    row['rc'] = suite.returncode
    row['wall_s'] = round(time.monotonic() - t0)
    for key, s in sorted(seen.items()):
        mount, test = key.split('.')
        tsv = RUN / 'results' / f'{mount}.tsv'
        verdict = re.search(rf'^{test}\t(\w+)', tsv.read_text(), re.M) if tsv.exists() else None
        row['tests'][key] = {'s': round((s['end'] or time.monotonic()) - s['start'], 1),
                             'verdict': verdict.group(1) if verdict else None}
    row['verdict_lines'] = [x[:600] for x in (out / 'harness.out').read_text().splitlines() if x.startswith('VERDICT')]
    row['failed'] = {}
    for tsv in sorted((RUN / 'results').glob('*.tsv')) if (RUN / 'results').exists() else []:
        bad = [x[:200] for x in tsv.read_text().splitlines() if '\tFAIL' in x]
        if bad:
            row['failed'][tsv.stem] = bad
    red = row['rc'] != 0
    reds += red
    if (RUN / 'results').exists():
        shutil.copytree(RUN / 'results', out / 'results')
    if red or a.keep_logs:
        (out / 'logs').mkdir()
        for log in RUN.glob('k21/*.log'):
            shutil.copy(log, out / 'logs' / log.name)
    with open(a.root / f'{a.name}.jsonl', 'a') as f:
        f.write(json.dumps(row) + '\n')
    for tree in (RUN, stores):
        subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(tree)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f'run {run} rc {row["rc"]} wall {row["wall_s"]} s reds {reds}', flush=True)
    if a.stop_after_reds and reds >= a.stop_after_reds:
        break
print('SERIES DONE', flush=True)
