# K044 cell (fable, Dec 18): virt_stats_readable's write-to-visible on the case's own directory, idle or under the seven-mount load.
# Per run: the case writes one byte into a fresh directory of mount 0 and samples DIR/.efs/stats --json once a second (the mount root's
# stats when the directory is not indexed yet, rc 75) until the content is visible or 300 s (5 refresh periods) have passed.
# Recorded: the generation before and after, when it advanced (seconds after the write), the period, every build duration observed,
# the allowance the suite uses (2 * (largest build + poll), tests/posix/posix_suite.py 2907-2919), the bound (period + allowance), the
# margin (bound minus the seconds after the write the generation advanced, or minus 300 s when it never did), and the daemon's
# query-build lines (start, end, skip) printed between the write and the end of the run.
# Run directories (cluster logs, samples, record) are KEPT: DIR/<arm>-<pair>/ ; the stores stay under EFS_STORE_ROOT. Nothing is deleted here.
#   stats_cell.py TREE START END OUT     (pairs START..END, each idle then load)
from pathlib import Path
import json, os, re, shutil, signal, subprocess, sys, threading, time
root = Path(sys.argv[1]); start, end = int(sys.argv[2]), int(sys.argv[3]); out = Path(sys.argv[4]); out.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k
SUITE = str(root / 'tests/posix/posix_suite.py')
CAP_S = 300


def query(argv):
    t = time.monotonic()
    try:
        r = subprocess.run([sys.executable] + argv, capture_output=True, timeout=60)
        rec = {'rc': r.returncode}
        if r.returncode == 0:
            j = json.loads(r.stdout)
            rec.update(boot=j['snapshot']['boot_id'], gen=j['snapshot']['generation'], period_ms=j['snapshot']['refresh_ms'],
                       start=j['snapshot'].get('build_started_ns'), built=j['snapshot'].get('built_ns'),
                       seq=j['snapshot'].get('build_seq'), done_seq=j['snapshot'].get('build_done_seq'),
                       build_ms=j['build']['total_ms'], complete=j['complete'], files=j['stats']['tree_files'], bytes=j['stats']['tree_bytes'])
    except Exception as e:  # noqa: BLE001
        rec = {'rc': -1, 'err': type(e).__name__}
    rec['poll_s'] = round(time.monotonic() - t, 3)
    return rec


def wait_first_publish(mount, limit_s=120):
    """The mount's first catalog publish (the initial capture can be refused BUSY and retried about a second later,
    raft_host.c initial retry). The write comes after it, so the arm measures the refresh period, not formation."""
    t = time.monotonic()
    while time.monotonic() - t < limit_s:
        if query([str(mount.path / '.efs' / 'stats'), '--json']).get('rc') == 0:
            return round(time.monotonic() - t, 2)
        time.sleep(0.5)
    raise RuntimeError(f'no catalog publish on {mount.path} within {limit_s} s')


def cell(arm, pair, mount, work):
    d = mount.path / f'cell-{arm}-{pair}'
    d.mkdir()
    first_wait_s = wait_first_publish(mount)
    write_iso = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime()) + f'.{int(time.time() * 1000) % 1000:03d}Z'
    t0 = time.monotonic()
    with open(d / 'a', 'wb') as f:
        f.write(b'x')
    rows = []
    gen_at_write = None
    adv = visible = None
    while True:
        t = round(time.monotonic() - t0, 2)
        rec = query([str(d / '.efs' / 'stats'), '--json'])
        if rec.get('rc') == 75 or rec.get('rc') != 0:
            root_rec = query([str(mount.path / '.efs' / 'stats'), '--json'])
            rec['root'] = {x: root_rec.get(x) for x in ('rc', 'gen', 'boot', 'period_ms', 'build_ms', 'start', 'built', 'seq', 'done_seq')}
            if root_rec.get('rc') == 0 and gen_at_write is None:
                gen_at_write = root_rec['gen']
        else:
            if gen_at_write is None:
                gen_at_write = rec['gen']
            if adv is None and rec['gen'] != gen_at_write:
                adv = t
            if rec.get('complete') and rec.get('files') == 1 and rec.get('bytes') == 1:
                visible = t
        rec['t'] = t
        rows.append(rec)
        if visible is not None or t >= CAP_S:
            break
        time.sleep(1)
    rows_ok = [r for r in rows if r.get('rc') == 0]
    builds = sorted({r['build_ms'] for r in rows_ok})
    poll = max([r['poll_s'] for r in rows] + [0]) + 0.5
    period = rows_ok[-1]['period_ms'] / 1000 if rows_ok else None
    build_max = (builds[-1] if builds else 0) / 1000
    allowance = 2 * (build_max + poll)
    bound = period + allowance if period else None
    margin = (round(bound - (adv if adv is not None else CAP_S), 2) if bound else None)
    # Replay of the suite's rule (tests/posix/posix_suite.py efs_wait_content) over the samples, using only what it had seen by each
    # sample: allowance = 2 * (largest build seen so far + poll so far); the change time starts at the write. suite_fail_s is the sample
    # time the suite would have failed at, or None when the rule would not have fired within the window.
    suite_fail = None; changed = 0.0; gen_seen = None; build_seen = poll_seen = 0.0
    for r in rows:
        src = r if r.get('rc') == 0 else r.get('root', {}) if r.get('root', {}).get('rc') == 0 else None
        poll_seen = max(poll_seen, r['poll_s'] + .5)
        if src is None:
            continue
        build_seen = max(build_seen, src['build_ms'] / 1000)
        if gen_seen != src['gen']:
            changed = r['t'] if gen_seen is not None else 0.0   # the first sample is the write's own view
            gen_seen = src['gen']
        period = src['period_ms'] / 1000
        if suite_fail is None and r['t'] - changed > period + 2 * (build_seen + poll_seen):
            suite_fail = r['t']
    return {'arm': arm, 'pair': pair, 'first_publish_wait_s': first_wait_s, 'write_iso': write_iso, 'gen_at_write': gen_at_write,
            'gen_last': rows_ok[-1]['gen'] if rows_ok else None,
            'advanced': adv is not None, 'advanced_s_after_write': adv, 'visible_s_after_write': visible,
            'suite_check_fail_s': suite_fail,
            'result': 'PASS' if visible is not None else 'FAIL', 'period_ms': period and round(period * 1000),
            'builds_ms_observed': builds, 'build_used_ms': round(build_max * 1000), 'poll_s': round(poll, 2),
            'allowance_s': round(allowance, 2), 'bound_s': bound and round(bound, 2), 'margin_s': margin,
            'samples': len(rows), 'not_indexed': sum(1 for r in rows if r.get('rc') == 75), 'rows': rows}


def run(arm, pair):
    run_dir = out / f'{arm}-{pair}'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp')
    work = Path(os.environ['TMPDIR']) / f'k044cell-{arm}-{pair}'
    work.mkdir(parents=True, exist_ok=True)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    loaders = []; rec = {'arm': arm, 'pair': pair}
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, quota='4G')
        c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
        mounts = [k.Mount(c, 1 + i % 3, f'm{i}') for i in range(7 if arm == 'load' else 1)]
        for m in mounts[1:]:
            loaders.append(subprocess.Popen(['bash', '-c', f'while :; do python3 {SUITE} {m.path} --suite core --jobs 8 --timeout-s 30 '
                                              f'--results {work}/{m.path.name}.tsv >/dev/null 2>&1; done'], start_new_session=True))
        time.sleep(10 if loaders else 1)
        rec.update(cell(arm, pair, mounts[0], work))
        # The suite's own case, on the same mount after the sample: its verdict under the rule as committed.
        tsv = work / 'suite.tsv'
        sr = subprocess.run([sys.executable, SUITE, str(mounts[0].path), '--suite', 'extras', '--filter', 'virt_stats_readable',
                             '--jobs', '1', '--timeout-s', '600', '--results', str(tsv)], capture_output=True, text=True, timeout=900)
        line = next((l for l in tsv.read_text().splitlines() if l.startswith('virt_stats_readable')), '') if tsv.exists() else ''
        f = line.split('\t')
        rec.update(suite_rc=sr.returncode, suite_result=f[1] if len(f) > 1 else '?', suite_detail=(f[2] if len(f) > 2 else '')[:300])
        rec['run_dir'] = str(run_dir)
    except Exception as e:  # noqa: BLE001
        rec.update(result='HARNESS', detail=f'{type(e).__name__}: {e}'[:400])
    finally:
        for p in loaders:
            try: os.killpg(p.pid, signal.SIGKILL)
            except OSError: pass
        try: c.stop_all()
        except Exception as e:  # noqa: BLE001
            rec['stop_error'] = str(e)[:200]
        # the query-build lines this run printed, from the member logs (every line in its run window)
        lines = []
        for n in (1, 2, 3):
            p = c.dir / f'n{n}.log'
            if p.exists():
                lines += [f'n{n} ' + l.strip()[:260] for l in p.read_text(errors='replace').splitlines()
                          if 'query-build:' in l and l[:24] >= rec.get('write_iso', '')[:24]]
        rec['query_build_lines'] = lines[:120]
        rec['query_build_count'] = len(lines)
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / 'record.json').write_text(json.dumps(rec, indent=1))
        # The harness deletes a store at exit once its link is gone, so the member logs are copied out, not moved.
        (run_dir / 'work').mkdir(parents=True, exist_ok=True)
        for n in (1, 2, 3):
            p = c.dir / f'n{n}.log'
            if p.exists(): shutil.copyfile(p, run_dir / 'work' / f'n{n}.log')
        for t in work.glob('*.tsv'): shutil.copyfile(t, run_dir / 'work' / t.name)
        shutil.rmtree(work, ignore_errors=True)
        with open(out / 'runs.jsonl', 'a') as f:
            f.write(json.dumps({k_: v for k_, v in rec.items() if k_ != 'rows'}) + '\n')
        print(json.dumps({k_: v for k_, v in rec.items() if k_ not in ('rows', 'query_build_lines')}), flush=True)
        print('query-build lines:', len(lines), flush=True)


if not k.fuse_ok():
    print('NOTRUN: FUSE unavailable'); sys.exit(2)
for pair in range(start, end + 1):
    for arm in os.environ.get('EFS_CELL_ARMS', 'idle,load').split(','):
        run(arm, pair)
