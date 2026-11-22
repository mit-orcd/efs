#!/usr/bin/env python3
"""Three bounded, leased replays with lock-phase attribution; no service changes.
Run as the run owner: python3 replay_attribute_locks.py REMOTE_RUN_ROOT
Requires that run's workload.py, two mounts and current allow_write lease.
Deletes transaction payloads and temporary failure records; prints compact JSON.
"""
import fcntl
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def main():
    root = Path(sys.argv[1]).resolve()
    lease = json.loads((root / 'lease.json').read_text())
    if not lease['allow_write'] or lease['valid_until'] <= time.time():
        raise SystemExit('No valid write lease')
    if len(sys.argv) == 2:
        for seed in (6973, 8006, 8007):
            try:
                result = subprocess.run([sys.executable, __file__, str(root), str(seed)],
                                        capture_output=True, text=True, timeout=45)
                print(json.dumps({'seed': seed, 'exit': result.returncode,
                                  'result': result.stdout.strip(), 'error': result.stderr[-500:]}), flush=True)
            except subprocess.TimeoutExpired:
                # No blind cleanup after a potentially stuck operation.
                print(json.dumps({'seed': seed, 'result': 'TIMEOUT; inspect owned replay namespace'}), flush=True)
                return 1
        return 0
    seed = int(sys.argv[2])
    sys.path.insert(0, str(root))
    spec = importlib.util.spec_from_file_location('deployed_workload', root / 'workload.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    failed = {}
    for name in ('flock', 'lockf'):
        original = getattr(fcntl, name)
        def observed(fd, op, *args, _name=name, _original=original):
            try:
                return _original(fd, op, *args)
            except OSError as error:
                failed.update(api=_name, phase='unlock' if op & fcntl.LOCK_UN else 'acquire', errno=error.errno)
                raise
        setattr(fcntl, name, observed)
    with tempfile.TemporaryDirectory(prefix='attribute-replay-', dir=root) as scratch:
        module.__file__ = str(Path(scratch) / 'workload.py')
        prefix = 'repro-lock-phases-' + str(seed)
        result = module.operation(root / 'mount-a', root / 'mount-b', prefix, 0, seed, 'attributes')
        if result.get('deleted') and not result.get('cleanup_error'):
            (root / 'mount-a' / prefix).rmdir()
        print(json.dumps({'result': result, 'lock_failure': failed}), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
