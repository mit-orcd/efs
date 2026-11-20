#!/usr/bin/env python3
"""Bounded continuous POSIX coverage; failures persist across ring reuse.

Run as the fixture owner: continuous_coverage.py ROOT. ROOT/run.json must
name this root, continuous mode, start epoch and exact source revision.
ROOT/posix/posix_suite.py is the committed suite copy. No acceptance budgets
are changed: all cases, one job, 1200-second outer safety ceiling.
An interrupted/outer-timed-out suite halts coverage, not the main workload.
"""
import collections
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

INTERVAL = 4800
SLOTS = 32
MAX_TSV = 1024 * 1024


def save(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, sort_keys=True))
    os.replace(tmp, path)


def parse_results(path):
    if path.stat().st_size > MAX_TSV:
        raise ValueError('coverage TSV exceeds bound')
    text = path.read_text()
    selected, rows = set(), {}
    for line in text.splitlines():
        if line.startswith('# select\t'):
            name = line.split('\t', 1)[1]
            if name in selected:
                raise ValueError('duplicate selected case')
            selected.add(name)
        elif line and not line.startswith('#') and line != 'test\tresult\tdetail':
            name, result, detail = line.split('\t', 2)
            if len(name) > 128 or name in rows or result not in ('PASS', 'FAIL', 'SKIP', 'NOTRUN'):
                raise ValueError('invalid or duplicate verdict')
            rows[name] = (result, detail[:256])
    if '# complete' not in text.splitlines() or not selected or set(rows) != selected:
        raise ValueError('incomplete coverage; no complete denominator')
    return rows


class CoverageStop(Exception):
    pass


def run_suite(cmd, timeout=1200):
    p = subprocess.Popen(cmd, start_new_session=True)
    def stop(*args):
        raise CoverageStop('coverage service stopped')
    old = signal.signal(signal.SIGTERM, stop)
    def terminate():
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
        # The suite leader may exit before a descendant that ignored TERM.
        # Its private process group is still ours; never leave it writing.
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        return p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        terminate()
        return None
    except BaseException:
        terminate()
        raise
    finally:
        signal.signal(signal.SIGTERM, old)


def step(root, manifest, now, runner=run_suite):
    """At most one due suite. Caller holds the lifetime exclusive file lock."""
    root = Path(root)
    state_path = root / 'coverage-state.json'
    try:
        state = json.loads(state_path.read_text())
    except FileNotFoundError:
        state = dict(source=manifest['source'], next_round=0, state='WAITING',
                     rounds=0, totals={}, failures={}, failure_overflow=0,
                     safety_notrun=0, missed_rounds=0)
    if state['source'] != manifest['source']:
        raise ValueError('revision changed without a new run boundary')
    if state['state'] == 'RUNNING':
        state['state'] = 'HALTED_INTERRUPTED'
        save(state_path, state)
    if state['state'].startswith('HALTED'):
        return state
    if (root / 'drain.request').exists():
        state['state'] = 'DRAINED'
        save(state_path, state)
        return state
    ordinal = state['next_round']
    if now < manifest['start'] + ordinal * INTERVAL:
        return state
    current = int((now - manifest['start']) // INTERVAL)
    state['missed_rounds'] += max(0, current - ordinal)
    ordinal = current
    state.update(next_round=ordinal + 1, last_round=ordinal, observed_at=now)
    try:
        lease = json.loads((root / 'lease.json').read_text())
        allowed = lease['allow_write'] is True and lease['valid_until'] > now
    except (OSError, ValueError, KeyError, TypeError):
        allowed = False
    slot = root / ('coverage-%02d.json' % (ordinal % SLOTS))
    receipt = dict(round=ordinal, source=manifest['source'], time=now)
    if not allowed:
        state['safety_notrun'] += 1
        state['state'] = receipt['state'] = 'NOTRUN_SAFETY'
    else:
        output = root / 'coverage-current.tsv'
        output.unlink(missing_ok=True)
        state['state'] = 'RUNNING'
        save(state_path, state)  # crash before receipt must never be called PASS
        cmd = [sys.executable, str(root / 'posix/posix_suite.py'),
               str(root / 'mount-a'), '--suite', 'all', '--jobs', '1',
               '--results', str(output)]
        try:
            rc = runner(cmd)
            if rc is None:
                state['state'] = receipt['state'] = 'HALTED_TIMEOUT'
            else:
                rows = parse_results(output)
                counts = collections.Counter(v[0] for v in rows.values())
                if rc not in (0, 1) or (rc == 0 and counts['FAIL']):
                    raise ValueError('exit/verdict mismatch')
                state['rounds'] += 1
                for verdict, count in counts.items():
                    state['totals'][verdict] = state['totals'].get(verdict, 0) + count
                for name, (verdict, detail) in rows.items():
                    if verdict != 'FAIL':
                        continue
                    if name not in state['failures'] and len(state['failures']) >= 64:
                        state['failure_overflow'] += 1
                        continue
                    failure = state['failures'].setdefault(name,
                        dict(count=0, first_round=ordinal, example=detail))
                    failure['count'] += 1
                    failure['last_round'] = ordinal
                state['state'] = receipt['state'] = 'COMPLETE_WITH_ISSUES' if counts['FAIL'] else 'COMPLETE'
                receipt.update(rc=rc, counts=dict(counts), selected=len(rows),
                               cases={name: value[0] for name, value in rows.items()})
        except Exception as e:
            state['state'] = receipt['state'] = 'HALTED_HARNESS'
            receipt['error'] = type(e).__name__ + ': ' + str(e)[:256]
        finally:
            # Keep compact verdicts and cumulative failures, not unbounded TSVs.
            output.unlink(missing_ok=True)
            output.with_suffix('.tsv.tmp').unlink(missing_ok=True)
    save(slot, receipt)
    state['last_receipt'] = receipt
    save(state_path, state)
    return state


def main(root):
    root = Path(root).resolve()
    manifest = json.loads((root / 'run.json').read_text())
    assert manifest['mode'] == 'continuous' and manifest.get('end') is None
    assert manifest['remote_root'] == str(root)
    assert len(manifest['source']) == 40 and all(c in '0123456789abcdef' for c in manifest['source'])
    with (root / 'coverage.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            state = step(root, manifest, time.time())
            if state['state'].startswith('HALTED') or state['state'] == 'DRAINED':
                return 1 if state['state'].startswith('HALTED') else 0
            time.sleep(10)


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1]))
