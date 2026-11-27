#!/usr/bin/env python3
"""K170: does the ior `write() ENOMEM` still happen on what devel carries? node9900, ior 4.0.0, one mount, 3 members.

  run:       ior_pairs.py run --harness H/ior_scaling.py --c TREE --d TREE --ior IOR --mpiexec MPIEXEC --out DIR --work DIR
  summarize: ior_pairs.py summarize --out DIR
  selftest:  ior_pairs.py selftest

Design (the coordinator's): arm C = control 6ede10a1e, arm D = devel 5360d98ee, alternated C D C D; 48 attempts per
arm at 32 tasks; 512 MiB per task, 2 MiB transfers, TCP. One attempt is one call of the ior_scaling.py harness (one
copy for both arms; all four phases, hard phase 10 segments, as in pairs.sh), started only when the 1-minute load is
under 2. The first 12 pairs ran on 2026-11-27 under the earlier design (commit ee27e815a: 12 pairs, gate 2, then 16
tasks), which ended NOT A REPRODUCER with C at 1; the extension to 48 and this gate were fixed after seeing them, and
they count. It runs by resuming into the same --out: pairs 13 to 48.
Verdict: any ENOMEM on D: OPEN, whatever C shows. Otherwise, with all 96 attempts recorded: VERIFY if C shows ENOMEM
in at least 3 of its 48, else NOT A REPRODUCER.

Shared host (added before pairs 13..48; the first 24 rows predate it and count): the load and the efsd, efs-fuse, cc1
and make processes outside this run are sampled at an attempt's start, every 5 s during it and at its end. An attempt
that saw a foreign efsd, cc1 or make is `shared` (efs-fuse is only recorded: the orcd-mini client is always mounted):
recorded, counted in neither arm, and replaced after the plan by one with the next index, at most 12 replacements.
An ENOMEM in a shared attempt is not counted and the summary names it; if it was D's and no counted D attempt has one,
the finished run is UNDECIDED, never VERIFY. An attempt starts only on a quiet
host (load under 2, no foreign efsd, cc1 or make); after 10 minutes without that the run stops.

Counting rules:
- ENOMEM: any ior line with `Cannot allocate memory` (any call, any phase) or any client
  `write-admission-fail ... rc=-12`. Either one counts; an attempt where only one side shows it is listed for reading.
  ior prints no errno for a failed close(), so such an attempt is a close failure unless the client log shows ENOMEM;
  other client lines with rc=-12 are listed, not counted.
- EAGAIN, EIO, short counts (`partial write(), N of` with N >= 0; N = -1 is the failed call itself) and close
  failures are counted per arm and are not K170's. An ior failure ends the attempt, so the table also gives how many
  attempts finished the easy write: only those had its full exposure.
- An attempt whose easy write was never launched, or that left no result.json or client log, is void: not recorded,
  the run stops. So does a load that stays at 2 or more, or a process or mount left under the attempt's work tree.
  Running again resumes after the recorded attempts; a void or unfinished attempt directory is first moved aside by
  hand and reported.

Each tree holds efsd, efs-fuse, efs-mgmt, scripts/client.sh and a `.commit` file naming its source.
"""
import argparse, json, os, re, shutil, statistics, subprocess, sys, tempfile, time
from pathlib import Path

COMMITS = {'C': '6ede10a1e', 'D': '5360d98ee'}
BLOCKS = ((32, 48),)  # (ior tasks, attempts per arm)
GATE_MIN = 3
REPEAT_CAP = 12
WATCHED = ('efsd', 'efs-fuse', 'cc1', 'make')
SHARING = ('efsd', 'cc1', 'make')
ERRNOS = {'enomem': ('Cannot allocate memory', -12), 'eagain': ('Resource temporarily unavailable', -11),
          'eio': ('Input/output error', -5)}
KINDS = ('enomem', 'eagain', 'eio', 'short', 'close', 'fsync', 'other')


def plan():
    return [(np, i, arm) for np, n in BLOCKS for i in range(1, n + 1) for arm in ('C', 'D')]


def classify(ior, client, failed):
    """ior: {phase: log text}; client: the client log; failed: the harness recorded an error."""
    row = {k: False for k in KINDS}
    row.update(ior_enomem=False, client_enomem=False, phases=[], lines=[], admission=[], rc12_other=0,
               pressure_exhausted=client.count('write-pressure-exhausted'))
    for phase, text in ior.items():
        for line in text.splitlines():
            hit = [k for k, (name, _) in ERRNOS.items() if name in line]
            short = re.search(r'partial (?:write|read)\(\), \d+ of', line)
            call = re.search(r'\b(close|fsync)\(\d+\) failed', line)
            if short:
                hit.append('short')
            if call:
                hit.append(call.group(1))
            if not hit:
                continue
            for k in hit:
                row[k] = True
            row['ior_enomem'] |= 'enomem' in hit
            if phase not in row['phases']:
                row['phases'].append(phase)
            if len(row['lines']) < 6:
                row['lines'].append(phase + ': ' + line.strip()[:240])
    for line in client.splitlines():
        m = re.search(r'write-admission-fail entry=(\S+) stage=(\S+) .*?\brc=(-?\d+)', line)
        if m:
            rc = int(m.group(3))
            row['admission'].append('entry=%s stage=%s rc=%d' % (m.group(1), m.group(2), rc))
            for k, (_, code) in ERRNOS.items():
                row[k] |= rc == code
            row['client_enomem'] |= rc == -12
        elif re.search(r'\brc=-12\b', line):
            row['rc12_other'] += 1
    row['admission'] = sorted(set(row['admission']))
    row['other'] = failed and not any(row[k] for k in KINDS if k != 'other')
    return row


def count(rows, np, arm, key=None):
    return sum(1 for r in rows if r['np'] == np and r['arm'] == arm and not r.get('shared') and (key is None or r[key]))


def next_repeat(rows):
    """The attempt that replaces a shared one, or None: no arm is short, or the cap is used up."""
    for np, n in BLOCKS:
        extra = [r['arm'] for r in rows if r['np'] == np and r['i'] > n]
        short = [arm for arm in 'CD' if count(rows, np, arm) < n]
        if short and len(extra) < REPEAT_CAP:
            return np, max(r['i'] for r in rows if r['np'] == np) + 1, min(short, key=lambda x: (extra.count(x), x))
    return None


def verdict(rows):
    if any(r['arm'] == 'D' and r['enomem'] and not r.get('shared') for r in rows):
        return 'OPEN'
    if not all(count(rows, np, arm) == n for np, n in BLOCKS for arm in 'CD'):
        return 'INCOMPLETE'
    if any(r['arm'] == 'D' and r['enomem'] for r in rows):  # shared: neither counted nor a pass
        return 'UNDECIDED: D ENOMEM in a shared attempt'
    return 'VERIFY' if count(rows, BLOCKS[0][0], 'C', 'enomem') >= GATE_MIN else 'NOT A REPRODUCER'


def load_rows(out):
    p = Path(out) / 'attempts.jsonl'
    return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []


def summarize(out):
    rows = load_rows(out)
    lines = ['verdict: ' + verdict(rows), '',
             '| tasks | arm | attempts | ENOMEM | EAGAIN | EIO | short | close | fsync | other | easy write finished '
             '| easy MiB/s median (min..max) |', '|' + '---|' * 12]
    for np, _ in BLOCKS:
        for arm in 'CD':
            v = [r['easy_MiBs'] for r in rows if r['np'] == np and r['arm'] == arm and not r.get('shared')
                 and r['easy_MiBs'] is not None]
            rate = '%.0f (%.0f..%.0f)' % (statistics.median(v), min(v), max(v)) if v else '-'
            lines.append('| %d | %s | %d | %s | %d | %s |' % (
                np, arm, count(rows, np, arm), ' | '.join(str(count(rows, np, arm, k)) for k in KINDS), len(v), rate))
    shared = [r for r in rows if r.get('shared')]
    repeats = sum(r['i'] > n for np, n in BLOCKS for r in rows if r['np'] == np)
    lines += ['', 'shared attempts (counted in neither arm): %d %s' % (len(shared), ' '.join(r['tag'] for r in shared)),
              'repeats run: %d of at most %d%s' % (repeats, REPEAT_CAP, ' (CAP HIT)' if repeats >= REPEAT_CAP and
                                                    verdict(rows) == 'INCOMPLETE' else '')]
    lines += ['ENOMEM IN A SHARED ATTEMPT, not in the verdict, to be decided: ' + r['tag'] for r in shared if r['enomem']]
    lines.append('')
    for r in rows:
        kinds = [k for k in KINDS if r[k]]
        review = r['ior_enomem'] != r['client_enomem']
        if kinds or review or r['rc12_other'] or r['foreign'] or r['harness_errors'] or r.get('shared'):
            if r.get('shared'):
                lines.append('%s shared: peak %s' % (r['tag'], r['host_peak']))
            lines.append('%s %s phases=%s admission=%s ior_enomem=%s client_enomem=%s%s rc12_other=%d exhausted=%d foreign=%d' % (
                r['tag'], ','.join(kinds) or '-', ','.join(r['phases']) or '-', r['admission'], r['ior_enomem'],
                r['client_enomem'], ' READ-THE-LOGS' if review else '', r['rc12_other'], r['pressure_exhausted'], r['foreign']))
            lines += ['    ' + x for x in r['lines'] + ['harness: ' + e[:240] for e in r['harness_errors']]]
    builds = sorted({(r['arm'], r['efsd'][:16], r['efs_fuse'][:16]) for r in rows})
    lines += ['', 'builds (arm, efsd sha256, efs-fuse sha256): %s' % builds]
    return '\n'.join(lines) + '\n'


def foreign(work, proc='/proc', me=None):
    """{name: count} of watched processes that are neither under this process nor name this run's work directory."""
    me, procs = me or os.getpid(), {}
    for p in os.listdir(proc):
        if p.isdigit():
            try:
                stat = open('%s/%s/stat' % (proc, p)).read()
                argv = open('%s/%s/cmdline' % (proc, p), 'rb').read().decode(errors='replace')
            except OSError:  # exited between listing and read
                continue
            head, tail = stat.rsplit(')', 1)
            procs[int(p)] = (int(tail.split()[1]), head.split('(', 1)[1], argv)
    found = dict.fromkeys(WATCHED, 0)
    for pid, (_, comm, argv) in procs.items():
        up = pid
        while up in procs and up != me:
            up = procs[up][0]
        if up != me and str(work) + '/' not in argv:
            for name in {comm, os.path.basename(argv.split('\0')[0])} & set(WATCHED):
                found[name] += 1
    return found


# Host adapters (the selftest replaces them).
def sample(work):
    return {'t': time.strftime('%H:%M:%S'), 'load': open('/proc/loadavg').read().strip(), 'n': foreign(work)}


def wait_quiet(work):
    for tries in range(61):  # up to 10 minutes for load under 2 and no foreign efsd or compile
        if os.getloadavg()[0] < 2 and not any(sample(work)['n'][k] for k in SHARING):
            return True
        if tries < 60:
            time.sleep(10)
    return False


def before_text():
    out = [time.strftime('%Y-%m-%d %H:%M:%S %z'), open('/proc/loadavg').read().strip()]
    for argv in (['screen', '-ls'], ['pgrep', '-u', str(os.getuid()), '-af',
                                     'efsd|efs-fuse|ior|sanitizer_check|make_test|qualify']):
        out.append(subprocess.run(argv, stdout=subprocess.PIPE, universal_newlines=True).stdout)
    return '\n'.join(out) + '\n'


def leftovers(runwork):
    """Processes and mounts still under this attempt's work tree: ours, so a person ends them by exact pid."""
    found = ['mount ' + l.split()[1] for l in open('/proc/mounts') if str(runwork) + '/' in l]
    for p in os.listdir('/proc'):
        if p.isdigit():
            try:
                c = open('/proc/%s/cmdline' % p, 'rb').read().decode(errors='replace').replace('\0', ' ')
            except OSError:  # exited between listing and read
                continue
            if str(runwork) + '/' in c:
                found.append('pid %s %s' % (p, c.strip()[:160]))
    return found


def remove_tree(path):
    subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(path)], check=True)


def attempt(a, np, i, arm):
    tag = 'np%d-%02d-%s' % (np, i, arm)
    adir = Path(a.out) / tag
    if adir.exists():
        raise SystemExit('%s exists without a recorded attempt: move it aside and report it' % adir)
    if not wait_quiet(a.work):
        raise SystemExit('host not quiet for 10 minutes before %s: %s' % (tag, sample(a.work)))
    adir.mkdir()
    (adir / 'before').write_text(before_text())
    seen = [sample(a.work)]
    with open(str(adir / 'harness.log'), 'w') as log:
        proc = subprocess.Popen([sys.executable, a.harness, 'run', '--tree', a.c if arm == 'C' else a.d, '--ior', a.ior,
                                 '--mpiexec', a.mpiexec, '--out', str(adir), '--work', a.work, '--tag', tag, '--members', '3',
                                 '--runs', '1', '--np', str(np), '--easy-t', '2m', '--easy-b', '512m', '--hard-s', '10',
                                 '--port-base', str(a.port_base)], stdout=log, stderr=subprocess.STDOUT)
        try:
            while True:
                try:
                    rc = proc.wait(timeout=5)
                    break
                except subprocess.TimeoutExpired:
                    seen.append(sample(a.work))
        except BaseException:
            proc.kill()
            raise
    seen.append(sample(a.work))
    (adir / 'host.json').write_text(json.dumps(seen) + '\n')
    peak = {k: max(s['n'][k] for s in seen) for k in WATCHED}
    name = tag + '-n3-r1'
    run, runwork = adir / name, Path(a.work) / name
    need = [run / 'result.json', run / 'ior-easy_write.log', run / 'efs-fuse-mnt0.log']
    missing = [p.name for p in need if not p.is_file()]
    if rc or missing:
        raise SystemExit('VOID %s: harness rc=%d missing=%s leftovers=%s' % (tag, rc, missing, leftovers(runwork)))
    res = json.loads(need[0].read_text())
    row = classify({p.name[4:-4]: p.read_text(errors='replace') for p in sorted(run.glob('ior-*.log'))},
                   need[2].read_text(errors='replace'), bool(res['errors']))
    row.update(tag=tag, np=np, i=i, arm=arm, easy_MiBs=res['MBs'].get('easy_write'), harness_errors=res['errors'],
               valid=res['valid'], foreign=len(res.get('foreign_procs', [])),
               efsd=res['comparison_config']['binaries']['efsd'], efs_fuse=res['comparison_config']['binaries']['efs-fuse'])
    row.update(shared=any(peak[k] for k in SHARING), host_start=seen[0], host_end=seen[-1], host_peak=peak,
               host_samples=len(seen))
    with open(str(Path(a.out) / 'attempts.jsonl'), 'a') as f:
        f.write(json.dumps(row) + '\n')
    print(tag, ','.join(k for k in KINDS if row[k]) or 'clean', row['easy_MiBs'], 'SHARED %s' % peak if row['shared'] else '',
          flush=True)
    left = leftovers(runwork)
    if left:
        raise SystemExit('left behind after %s (recorded): %s' % (tag, left))
    if runwork.exists():  # a failed run keeps its stores; the logs are already in the attempt directory
        remove_tree(runwork)


def run(a):
    inherited = sorted(k for k in os.environ if k.startswith('EFS_'))
    if inherited:
        raise SystemExit('refusing to run with inherited ' + ', '.join(inherited))
    for arm, tree in (('C', a.c), ('D', a.d)):
        got = (Path(tree) / '.commit').read_text().strip()
        if not got.startswith(COMMITS[arm]):
            raise SystemExit('arm %s tree is %s, want %s' % (arm, got, COMMITS[arm]))
    Path(a.out).mkdir(parents=True, exist_ok=True)
    done = {r['tag'] for r in load_rows(a.out)}
    try:
        for np, i, arm in plan():
            if 'np%d-%02d-%s' % (np, i, arm) not in done:
                attempt(a, np, i, arm)
        while next_repeat(load_rows(a.out)):
            attempt(a, *next_repeat(load_rows(a.out)))
    finally:
        (Path(a.out) / 'summary.txt').write_text(summarize(a.out))
    print(verdict(load_rows(a.out)))


def selftest():
    # The EAGAIN, partial and close lines are ior 4.0.0 output seen on this project; the ENOMEM line is the same
    # WARNING with the other strerror (no captured copy).
    again = 'WARNING: write(25, 0x7f0, 2097152) failed Resource temporarily unavailable\n'
    nomem = 'WARNING: write(25, 0x7f0, 2097152) failed Cannot allocate memory\n'
    gone = 'WARNING: task 0, partial write(), -1 of 2097152 bytes at offset 1331691520\n'
    adm = ('x write-admission-fail entry=write_buf stage=buffer ino=1 size=2097152 offset=0 flags=1 rc=%d '
           'now_ms=1 deadline_ms=2\n')
    r = classify({'easy_write': nomem + gone}, adm % -12, True)
    assert r['enomem'] and r['ior_enomem'] and r['client_enomem'] and not r['short'] and not r['other'], r
    assert r['admission'] == ['entry=write_buf stage=buffer rc=-12'] and r['phases'] == ['easy_write']
    r = classify({'easy_write': again + gone.replace('-1 of', '1048576 of')}, adm % -11, True)
    assert r['eagain'] and r['short'] and not r['enomem'], r
    r = classify({'hard_write': 'ERROR: close(27) failed, (aiori-POSIX.c:827)\n'}, 'flush ino=1 rc=-12\n', True)
    assert r['close'] and not r['enomem'] and r['rc12_other'] == 1 and not r['other'], r
    r = classify({'easy_write': ''}, adm % -12, True)
    assert r['enomem'] and r['client_enomem'] and not r['ior_enomem']
    assert classify({'easy_write': 'ERROR: x\n'}, '', True)['other']
    assert not any(classify({'easy_write': 'Max Write: 1\n'}, '', False)[k] for k in KINDS)
    p = plan()
    assert len(p) == 96 and p[:4] == [(32, 1, 'C'), (32, 1, 'D'), (32, 2, 'C'), (32, 2, 'D')]
    assert p[24] == (32, 13, 'C') and p[-1] == (32, 48, 'D')
    stub = r'''
import json, os, sys
from pathlib import Path
a = dict(zip(sys.argv[2::2], sys.argv[3::2]))
tag = a['--tag']; run = Path(a['--out']) / (tag + '-n3-r1'); run.mkdir()
(Path(a['--work']) / run.name).mkdir(parents=True)
plan = json.loads(Path(__file__).with_name('stub.json').read_text())
with open(__file__ + '.calls', 'a') as f: f.write(tag + '\n')
Path(__file__ + '.now').write_text(tag)
bad = tag in plan['nomem']
if tag not in plan['void']: (run / 'ior-easy_write.log').write_text(NOMEM if bad else 'ok\n')
(run / 'efs-fuse-mnt0.log').write_text('')
(run / 'result.json').write_text(json.dumps({'errors': ['easy_write failed'] if bad else [], 'valid': not bad,
    'MBs': {} if bad else {'easy_write': 400.0}, 'foreign_procs': [],
    'comparison_config': {'binaries': {'efsd': 'e' * 64, 'efs-fuse': 'f' * 64}}}))
'''.replace('NOMEM', repr(nomem))
    g = globals()
    saved = {k: g[k] for k in ('wait_quiet', 'sample', 'before_text', 'leftovers', 'remove_tree', 'BLOCKS')}
    stuck, busy, last = [], [lambda tag: False], []

    def fake_sample(work):  # the stub leaves its tag, so only the sample after its call (the end sample) sees it
        now = Path(last[0].harness + '.now')
        tag = now.read_text() if now.exists() else ''
        if tag:
            now.unlink()
        return {'t': '', 'load': '', 'n': dict(dict.fromkeys(WATCHED, 0), **{'efs-fuse': 1, 'cc1': int(busy[0](tag))})}

    # The real process scan, on a made-up /proc: 100 is this process.
    with tempfile.TemporaryDirectory(prefix='efs-k170-ior-proc-') as fake:
        for pid, ppid, comm, argv in ((100, 1, 'python3', 'python3'), (101, 100, 'efsd', './efsd'),
                                      (102, 101, 'make', 'make'), (200, 1, 'efsd', '/x/efsd\0-d'),
                                      (201, 1, 'efs-fuse', './efs-fuse\0/orcd'), (202, 1, 'efs-fuse', 'efs-fuse\0/w/run/mnt0'),
                                      (203, 1, 'cc1', '/usr/libexec/cc1\0-quiet'), (204, 1, 'cmake', 'cmake'),
                                      (205, 204, 'gmake (x)', 'make\0-j')):
            d = Path(fake) / str(pid)
            d.mkdir()
            (d / 'stat').write_text('%d (%s) S %d 0 0\n' % (pid, comm, ppid))
            (d / 'cmdline').write_bytes(argv.encode())
        got = foreign('/w', fake, 100)
        assert got == {'efsd': 1, 'efs-fuse': 1, 'cc1': 1, 'make': 1}, got
    # A host that stays busy: 60 waits of 10 s, then give up.
    naps, nap = [], time.sleep
    g['sample'], time.sleep = (lambda w: {'n': dict.fromkeys(WATCHED, 1)}), naps.append
    try:
        assert not wait_quiet('/w') and sum(naps) == 600, naps
    finally:
        g['sample'], time.sleep = saved['sample'], nap
    g.update(wait_quiet=lambda w: True, sample=fake_sample, before_text=lambda: '', remove_tree=shutil.rmtree,
             leftovers=lambda w: ['pid 1'] if w.name in stuck else [])
    try:
        def case(nomem_tags, void=()):
            d = Path(tempfile.mkdtemp(prefix='k170-ior-', dir=str(base)))
            for arm in 'CD':
                (d / arm).mkdir()
                (d / arm / '.commit').write_text(COMMITS[arm] + 'ffff\n')
            (d / 'h.py').write_text(stub)
            (d / 'stub.json').write_text(json.dumps({'nomem': list(nomem_tags), 'void': list(void)}))
            last[:] = [argparse.Namespace(harness=str(d / 'h.py'), c=str(d / 'C'), d=str(d / 'D'), ior='ior', mpiexec='mpiexec',
                                          out=str(d / 'out'), work=str(d / 'work'), port_base=19300)]
            return last[0]

        def calls(a):
            return Path(a.harness + '.calls').read_text().split()

        def dies(a, text):
            try:
                run(a)
            except SystemExit as e:
                assert text in str(e), e
            else:
                raise AssertionError('run did not stop: ' + text)

        with tempfile.TemporaryDirectory(prefix='efs-k170-ior-selftest-') as base:
            base = Path(base)
            two = ('np32-09-C', 'np32-20-C')
            a = case(two)  # C one short of the gate
            run(a)
            assert len(calls(a)) == 96 and verdict(load_rows(a.out)) == 'NOT A REPRODUCER' and not os.listdir(a.work)
            three = two + ('np32-48-C',)
            a = case(three)  # the first 12 pairs recorded, then resumed to 48
            g['BLOCKS'] = ((32, 12),)
            run(a)
            g['BLOCKS'] = saved['BLOCKS']
            assert len(calls(a)) == 24 and verdict(load_rows(a.out)) == 'INCOMPLETE'
            run(a)
            assert len(calls(a)) == 96 and calls(a)[24] == 'np32-13-C' and len(load_rows(a.out)) == 96
            assert verdict(load_rows(a.out)) == 'VERIFY'
            assert '| 32 | C | 48 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 45 | 400' in summarize(a.out), summarize(a.out)
            for tags in (three + ('np32-30-D',), ('np32-30-D',)):  # D decides, with or without C at the gate
                a = case(tags)
                run(a)
                assert len(calls(a)) == 96 and verdict(load_rows(a.out)) == 'OPEN'
            # Shared attempts leave both counts and are replaced; a D ENOMEM in one is neither OPEN nor a pass.
            a = case(three + ('np32-13-D',))
            busy[0] = lambda tag: tag in ('np32-13-D', 'np32-14-C')
            run(a)
            rows, text = load_rows(a.out), summarize(a.out)
            assert len(calls(a)) == 98 and calls(a)[-2:] == ['np32-49-C', 'np32-50-D'], calls(a)[-3:]
            assert count(rows, 32, 'C') == count(rows, 32, 'D') == 48 and verdict(rows).startswith('UNDECIDED')
            assert 'neither arm): 2 np32-13-D np32-14-C' in text and 'to be decided: np32-13-D' in text, text
            assert 'repeats run: 2 of at most 12\n' in text
            a = case(three)
            busy[0] = lambda tag: tag == 'np32-14-C'
            run(a)
            assert len(calls(a)) == 97 and verdict(load_rows(a.out)) == 'VERIFY'
            a = case(three)
            busy[0] = lambda tag: tag.endswith('-D') and int(tag.split('-')[1]) >= 40
            run(a)
            assert len(calls(a)) == 108 and verdict(load_rows(a.out)) == 'INCOMPLETE' and '(CAP HIT)' in summarize(a.out)
            run(a)
            assert len(calls(a)) == 108
            busy[0] = lambda tag: False
            a = case(two, void=('np32-03-D',))
            dies(a, 'VOID np32-03-D')
            assert len(load_rows(a.out)) == 5
            dies(a, 'exists without a recorded attempt')
            a = case(two)
            stuck.append('np32-01-D-n3-r1')
            dies(a, 'left behind after np32-01-D')
            assert len(load_rows(a.out)) == 2 and (Path(a.work) / stuck[0]).exists()
            del stuck[:]
            run(a)
            assert len(calls(a)) == 96 and len(load_rows(a.out)) == 96
            a = case(two)
            (Path(a.d) / '.commit').write_text('0000\n')
            dies(a, 'arm D tree is 0000')
    finally:
        g.update(saved)
    print('selftest ok')


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    r = sp.add_parser('run')
    for name in ('harness', 'c', 'd', 'ior', 'mpiexec', 'out', 'work'):
        r.add_argument('--' + name, required=True)
    r.add_argument('--port-base', type=int, default=19300)
    sp.add_parser('summarize').add_argument('--out', required=True)
    sp.add_parser('selftest')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        selftest()
    elif a.cmd == 'summarize':
        print(summarize(a.out), end='')
    else:
        run(a)


if __name__ == '__main__':
    main()
