#!/usr/bin/env python3
"""k33_daemons' janitor under more than 1,024 short-lived guarded pids.

It keeps a pidfd per guarded process. Fds of exited processes it must close, or at the usual limit of 1,024 it dies
of EMFILE and the next guard() raises BrokenPipeError (K274's mounted cells, after hundreds of mounts)."""
import os, resource, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

if not hasattr(os, 'pidfd_open') or not Path('/proc/self/fd').is_dir():
    print('k33 janitor: NOTRUN (no pidfd or /proc)')
    raise SystemExit(0)
BATCH, ROUNDS = 100, 11
_, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
resource.setrlimit(resource.RLIMIT_NOFILE, (1024, hard))   # the janitor inherits it


def holds(pid):
    """Whether the janitor has a pidfd of PID: it has then read that guard() line and all before it."""
    for info in Path(f'/proc/{k._janitor.pid}/fdinfo').glob('*'):
        try:
            if f'Pid:\t{pid}\n' in info.read_text():
                return True
        except OSError:
            pass
    return False


k.guard('mount', '/nonexistent-k33-janitor')   # starts the janitor, opens no fd
for r in range(ROUNDS):
    batch = [subprocess.Popen(['sleep', '60']) for _ in range(BATCH)]
    for p in batch:
        k.guard('pid', p.pid)
    end = time.monotonic() + 10
    while k._janitor.poll() is None and not holds(batch[-1].pid):
        assert time.monotonic() < end, f'round {r}: the janitor did not take the batch'
        time.sleep(0.01)
    assert k._janitor.poll() is None, f'round {r}: the janitor died, rc {k._janitor.returncode}'
    fds = len(os.listdir(f'/proc/{k._janitor.pid}/fd'))
    for p in batch:
        p.kill()
        p.wait()
assert fds < 2 * BATCH, f'the janitor holds {fds} fds for {BATCH} live pids'
print(f'k33 janitor: {BATCH * ROUNDS} short-lived pids guarded, pidfds of exited ones closed PASS')
