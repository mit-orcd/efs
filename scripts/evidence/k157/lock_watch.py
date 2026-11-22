#!/usr/bin/env python3
"""K157 evidence: watch every efs-fuse client and the mount lock without touching the lock.

usage: lock_watch.py LOCK_FILE_OR_DIR LOG   (runs until it is sent SIGTERM)
Every 20 ms it samples: which `client.sh ... stop` commands run, each efs-fuse process (leader state, states of
its tasks, whether any task still holds the lock file open), and the FLOCK entries of /proc/locks for the lock's
inode (a read, not a flock attempt, so the real start is never disturbed). A line is written on every change:
  <epoch seconds, ms> stop=<n> locks=<pids holding the flock> fuse=<pid:leader state:task states[:holds]>...
The moment `stop=` drops to 0 is the moment `client.sh stop` returned; the first line after it with `locks=-`
is the moment the lock was free. Linux only."""
import os
from pathlib import Path
import signal
import sys
import time

running = True
signal.signal(signal.SIGTERM, lambda *_: globals().update(running=False))


def stat_state(path):
    try:
        return path.read_text().rsplit(')', 1)[1].split()[0]
    except (OSError, IndexError):
        return None


def main():
    target, log = Path(sys.argv[1]), open(sys.argv[2], 'a', buffering=1)
    last = None
    ino = None
    while running:
        if ino is None:
            for f in ([target] if target.is_file() else target.rglob('.efs-*.lock') if target.is_dir() else []):
                ino = os.stat(f).st_ino
                lock = str(f)
        stops, fuse = 0, []
        for p in Path('/proc').iterdir():
            if not p.name.isdigit():
                continue
            try:
                comm = (p / 'comm').read_text().strip()
                if comm == 'efs-fuse':
                    tasks = {}
                    holds = False
                    for t in (p / 'task').iterdir():
                        s = stat_state(t / 'stat')
                        if s:
                            tasks[s] = tasks.get(s, 0) + 1
                        if ino and not holds:
                            try:
                                holds = any(os.readlink(f) == lock for f in (t / 'fd').iterdir())
                            except OSError:
                                pass
                    fuse.append(f'{p.name}:{stat_state(p / "stat")}:' + ','.join(f'{k}{v}' for k, v in sorted(tasks.items())) + (':holds' if holds else ''))
                elif comm in ('bash', 'client.sh'):
                    c = (p / 'cmdline').read_bytes().split(b'\0')
                    if any(x.endswith(b'client.sh') for x in c) and b'stop' in c:
                        stops += 1
            except OSError:
                continue
        locks = []
        if ino:
            for line in Path('/proc/locks').read_text().splitlines():
                f = line.split()
                if len(f) >= 6 and f[1] == 'FLOCK' and f[5].endswith(f':{ino}'):
                    locks.append(f[4])
        state = f'stop={stops} locks={",".join(locks) or "-"} fuse=' + (' '.join(fuse) or '-')
        if state != last:
            log.write(f'{time.time():.3f} {state}\n')
            last = state
        time.sleep(0.02)


if __name__ == '__main__':
    main()
