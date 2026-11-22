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


def run_suite(cmd, timeout=1200, *, env=None, allow_continue=None):
    """Optional bounded callback gates launch and each 250 ms wait.

    Callback false/exception cancels the suite, never reports a complete run.
    Caller must provide a nonblocking check and retain cgroup ownership for
    nested sessions; process-group cleanup alone cannot cover those workers.
    """
    p = None
    stop_requested = False
    def stop(*args):
        nonlocal stop_requested
        # A signal can arrive inside Popen before ownership is assigned.
        # Remember it rather than unwinding and losing the newly born child.
        if p is None:
            stop_requested = True
        else:
            raise CoverageStop('coverage service stopped')
    old = signal.signal(signal.SIGTERM, stop)
    def terminate():
        if p is None:
            return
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
        if allow_continue is not None and not allow_continue():
            raise CoverageStop('coverage authorization refused before spawn')
        options = {} if env is None else {'env': env}
        p = subprocess.Popen(cmd, start_new_session=True, **options)
        if stop_requested:
            raise CoverageStop('coverage service stopped during spawn')
        if allow_continue is None:
            return p.wait(timeout=timeout)
        deadline = time.monotonic() + timeout
        while True:
            if not allow_continue():
                raise CoverageStop('coverage authorization revoked')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(cmd, timeout)
            try:
                return p.wait(timeout=min(.25, remaining))
            except subprocess.TimeoutExpired:
                if time.monotonic() >= deadline:
                    raise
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
    diagnostic = manifest.get('diagnostic')
    put_attribution = isinstance(diagnostic, dict) and diagnostic.get('mode') == 'put-attribution'
    if 'instrumentation_build' in manifest and not put_attribution:
        raise ValueError('instrumentation build requires PUT attribution coverage mode')
    if put_attribution:
        from put_attribution import validate_manifest
        validate_manifest(manifest)
    names_phase = isinstance(diagnostic, dict) and diagnostic.get('mode') == 'names-phase-only'
    if names_phase:
        from names_phase_only import metadata
        if (not manifest.get('identity', '').startswith('mac-continuous-diagnostic-')
                or diagnostic != metadata()):
            raise ValueError('invalid names diagnostic scope')
    phase_only = isinstance(diagnostic, dict) and diagnostic.get('mode') == 'deep-phase-only'
    if phase_only:
        from deep_phase_only import metadata
        if (not manifest.get('identity', '').startswith('mac-continuous-diagnostic-')
                or manifest['diagnostic'] != metadata()):
            raise ValueError('invalid phase-only diagnostic scope')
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
    if (phase_only or put_attribution or names_phase) and state['rounds'] >= 1:
        state['state'] = 'DRAINED'
        save(state_path, state)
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
               str(root / ('mount-b' if put_attribution else 'mount-a')), '--suite', 'all', '--jobs', '1',
               '--results', str(output)]
        try:
            if put_attribution:
                from put_attribution import Collector
                collector = Collector(root, manifest)
                try:
                    if not collector.boundary('before-round'):
                        raise ValueError('PUT attribution provenance unavailable before round')
                    receipt['put_attribution'] = collector.result()
                    save(slot, receipt)  # retain before boundary even if controller is killed
                    try:
                        rc = runner(cmd, timeout=1200)
                    finally:
                        collector.boundary('after-round')
                finally:
                    receipt['put_attribution'] = collector.result()
            elif names_phase:
                from names_phase_only import Collector
                from diagnostic_lease import DiagnosticLease
                from diagnostic_containment import verify_current
                authorization = DiagnosticLease(root, manifest)
                if not authorization():
                    raise CoverageStop('names diagnostic authorization refused')
                receipt['containment'] = verify_current(manifest)
                collector = Collector()
                try:
                    with collector:
                        rc = runner(cmd, timeout=1200, env=collector.env,
                                    allow_continue=authorization)
                finally:
                    if hasattr(collector, 'summary'):
                        receipt['names_phase'] = collector.result()
                receipt['names_phase']['suite_exit'] = rc
            elif phase_only:
                from deep_phase_only import Collector
                collector = Collector()
                try:
                    with collector:
                        rc = runner(cmd, timeout=1200, env=collector.env)
                finally:
                    if hasattr(collector, 'summary'):
                        receipt['deep_phase'] = collector.result()
                receipt['deep_phase']['suite_exit'] = rc
            else:
                rc = runner(cmd)
            if rc is None:
                state['state'] = receipt['state'] = 'HALTED_TIMEOUT'
            else:
                rows = parse_results(output)
                if phase_only:
                    receipt['deep_phase']['case_verdicts'] = {name: rows[name] for name in
                        ('dir_deep_nesting', 'dir_deep_nesting_beyond_64') if name in rows}
                if names_phase:
                    if 'names_crazy_dirs' not in rows:
                        raise ValueError('filename case missing from suite denominator')
                    receipt['names_phase']['case_verdict'] = rows['names_crazy_dirs']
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
