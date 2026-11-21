"""Fail-closed allocated store measurement for a deleting Linux fixture."""
import os
import subprocess


def store_bytes(root, runner=subprocess.run):
    """Retry one inconsistent du walk; never admit using a partial total.

    Reclamation atomically replaces temporary files while du walks. Any failed
    walk (including permission/I/O failures) remains an error unless an entire
    fresh walk succeeds. Fixed admission thresholds belong to the caller.
    """
    root = os.fspath(root)
    for attempt in range(2):
        result = runner(['du', '-sk', '--', root], capture_output=True,
                        text=True, timeout=10)
        if result.returncode == 0:
            fields = result.stdout.split()
            if not fields or not fields[0].isdigit():
                raise RuntimeError('invalid store usage result')
            return int(fields[0]) * 1024
    raise RuntimeError('store usage inspection failed: ' + result.stderr[-300:])
