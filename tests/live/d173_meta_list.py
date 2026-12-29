"""Run only the reviewed, mount-free D173/D184 fixtures, one cluster at a time.

Use --list to print the plan without touching a host. For execution, book
fcstor012 first and set EFS_STORE_ROOT to a private /data1/NN/<run> directory.
Each invocation retains its own results.tsv, case logs, fixtures and stores.
"""
import argparse
import csv
import os
from pathlib import Path
import re
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from store_root import store_root  # noqa: E402

HOST = 'fcstor012'
BINARIES = ('efsd', 'efsd-meta')
# Wall limits in seconds. The measured runtime is recorded for every invocation.
BUDGET = dict(cycle=180, kill=480, transfer=480, image=480, spread=120, membership=300, inspect=300)
FIELDS = ('case', 'binary', 'mode', 'host', 'ports', 'mount', 'budget_s', 'elapsed_s',
          'result', 'reason', 'output', 'command')


def plan(case, binary):
    base = 24345 + 3 * (BINARIES.index(binary) * len(BUDGET) + list(BUDGET).index(case))
    if base + 2 > 24399:
        raise ValueError('D173 port range exhausted')
    if case == 'inspect':
        # The inspector reads the closed input, so there is no running daemon.
        return 'offline', '-', ['tests/live/d173_inspect.py', '--larger']
    full = binary == 'efsd' and case != 'membership'
    daemon = 'tests/faults/' + binary if case in ('spread', 'image') else binary
    if case == 'cycle':
        test = ['tests/test_d173_cycle.py']
    elif case in ('kill', 'transfer', 'image'):
        test = ['tests/test_d173_interrupt.py', case]
    elif case == 'spread':
        test = ['tests/test_d173_spread_dir.py']
    elif case == 'membership':
        # Only metadata-only startup enforces the stopped-store refusal.
        test = ['tests/live/d173_missing_membership.py']
    else:
        raise ValueError(case)
    test += ['--binary', daemon, '--base', str(base)]
    if full:
        test.append('--full')
    return 'full' if full else 'metadata-only', f'{base}-{base + 2}', test


def missing_proof(case, log):
    """The status line alone cannot prove the intended transition."""
    patterns = {
        'cycle': [r'Both membership records applied on all three members',
                  r'D173 cold restart verified', r'D173 rejoin verified',
                  r'Negative control detected one extra row on the copy:',
                  r'D173 restart and rejoin PASS [1-9]\d* stable names'],
        'kill': [r'D173 SIGKILL confirmed [1-9]\d*'],
        'transfer': [rf'moved group {g} from ([123]) to (?!\1)[123]' for g in (0, 2)],
        'image': [r'log \(last, floor\) at stop .* at rejoin ',
                  r'image evidence import applied and INSTALLED group=[02] incl=\d+'],
        'spread': [r'D173 spread dir: kind 70 confirmed in groups 0 and 2',
                   r'D173 spread dir: mtime .*\[1000, \d+, 2000\] ok', r'D173 spread dir PASS'],
        'membership': [rf'omitted {mask} exit 1 named True changed \[\]' for mask in (1, 3)]
                      + [r'omitted 2 started True']
                      + [r'D173 missing membership PASS'],
        'inspect': [r'inspection rows g0=10000 g2=10000 digests equal source unchanged',
                    r'D173 larger inspection PASS'],
    }[case]
    if case in ('kill', 'transfer', 'image'):
        confirmed = 1202 if case == 'image' else 362
        patterns += [f'checked {confirmed} confirmed names, no duplicates', f'D173 {case} PASS']
    if case in ('cycle', 'kill', 'transfer', 'image'):
        patterns += [rf'group {g} applied [1-9]\d* rows [1-9]\d*' for g in (0, 2)]
    for pat in patterns:
        if not re.search('^' + pat, log, re.M):
            return 'missing evidence: ' + pat
    return ''


def verdict(case, rc, text):
    skipped = re.search(r'(?im)^\s*(?:NOTRUN|SKIP(?:PED)?)\b.*', text)
    if rc == 77 or (skipped and rc in (0, 1)):
        return 'NOTRUN', skipped[0].strip() if skipped else 'exit 77'
    if rc:
        return 'FAIL', f'exit {rc}'
    reason = missing_proof(case, text)
    return ('NOTRUN', reason) if reason else ('PASS', '-')


def run_case(case, cmd, ports, output):
    output.mkdir()
    stores, tmp = output / 'stores', output / 'tmp'
    stores.mkdir()
    tmp.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env.update(EFS_STORE_ROOT=str(stores), TMPDIR=str(tmp), EFS_TRANSPORT='tcp', EFS_TEST_KEEP_WORK='1')
    env['EFS_EVIDENCE_PORTS'] = ports if ports != '-' else '24345-24399'
    log = output / 'case.log'
    with log.open('xb') as stream:
        child = subprocess.Popen(cmd, cwd=ROOT, env=env, start_new_session=True,
                                 stdout=stream, stderr=subprocess.STDOUT)
        try:
            rc = child.wait(timeout=BUDGET[case])
        except subprocess.TimeoutExpired:
            return 'FAIL', 'time budget exceeded'
        finally:
            # Only the private session of this one invocation. Give the
            # fixture its normal finally path before stopping descendants.
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
                try:
                    child.wait(timeout=110)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGTERM)
                    child.wait(timeout=30)
    return verdict(case, rc, log.read_text(errors='replace'))


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument('--case', choices=BUDGET, action='append', help='repeat to select several cases')
    ap.add_argument('--binary', choices=BINARIES, help='default: both')
    ap.add_argument('--list', action='store_true', help='show selected rows without running them')
    args = ap.parse_args()
    if args.list:
        directory = Path('$EFS_STORE_ROOT/meta-list-<run>')
    else:
        if socket.gethostname().split('.')[0] != HOST:
            ap.error(f'expected {HOST} (use --list for the offline plan)')
        root = store_root()
        if not re.fullmatch(r'/data1/\d\d/[^/]+(?:/[^/]+)*', root):
            ap.error('expected a private /data1/NN/<run> directory')
        directory = Path(tempfile.mkdtemp(prefix='meta-list-', dir=root))
        print('retained results', directory / 'results.tsv', file=sys.stderr, flush=True)
    failed = False
    results = None if args.list else (directory / 'results.tsv').open('x', newline='')
    try:
        writers = [csv.writer(f, delimiter='\t', lineterminator='\n') for f in (sys.stdout, results) if f]
        for writer in writers:
            writer.writerow(FIELDS)
        for case in dict.fromkeys(args.case or BUDGET):
            for binary in ([args.binary] if args.binary else BINARIES):
                mode, ports, test = plan(case, binary)
                cmd = [sys.executable, '-E', '-B', '-u', *test]
                output = directory / (case + '-' + binary)
                elapsed, result, reason = '-', 'PLANNED', '-'
                if not args.list:
                    started = time.monotonic()
                    try:
                        result, reason = run_case(case, cmd, ports, output)
                    except OSError as exc:
                        result, reason = 'NOTRUN', str(exc)
                    elapsed = f'{time.monotonic() - started:.3f}'
                    failed |= result != 'PASS'
                for writer in writers:
                    writer.writerow((case, binary, mode, HOST, ports, 'no', BUDGET[case], elapsed,
                                     result, reason, output, shlex.join(cmd)))
                sys.stdout.flush()
                if results:
                    results.flush()
    finally:
        if results:
            results.close()
    return int(failed)


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    sys.exit(main())
