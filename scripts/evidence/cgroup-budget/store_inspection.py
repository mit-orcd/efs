"""Bounded du rescan when this fixture removes a file during inspection."""
import subprocess
import time


def inspect_store(path, run=subprocess.run, clock=time.monotonic):
    deadline = clock() + 4
    attempts = []
    for _ in range(3):
        remaining = deadline - clock()
        if remaining <= 0:
            raise TimeoutError('store inspection deadline')
        p = run(['du', '-sx', '-B1', str(path)], capture_output=True,
                text=True, timeout=remaining, env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'})
        attempts.append({'rc': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr})
        if p.returncode == 0:
            fields = p.stdout.rstrip('\n').split('\t')
            if len(fields) != 2 or fields[1] != str(path) or not fields[0].isdigit():
                return {'ok': False, 'attempts': attempts}
            return {'ok': True, 'bytes': int(fields[0]), 'attempts': attempts}
        errors = p.stderr.splitlines()
        prefix = "du: cannot access '" + str(path) + '/'
        suffix = "': No such file or directory"
        if p.returncode != 1 or not errors or not all(
                line.startswith(prefix) and line.endswith(suffix) and
                '/../' not in line[len("du: cannot access '"):-len(suffix)]
                for line in errors):
            break
    return {'ok': False, 'attempts': attempts}
