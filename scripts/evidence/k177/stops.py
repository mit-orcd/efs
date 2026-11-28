#!/usr/bin/env python3
"""K177 window: many ordinary stops of healthy mounts; the tool's refusal is
instrumented to print what the client looked like at the verdict.
usage: stops.py TREE SECONDS BALLAST_PROCS  (3 loopback members, 8 mounts)
TREE is a built source tree; its scripts/client_processes.py is instrumented in
place, so give it a throwaway copy."""
import os, subprocess, sys, tempfile, threading, time, shutil
from pathlib import Path
tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree/'tests'))
import k33_daemons as k

tool = tree/'scripts/client_processes.py'
text = tool.read_text()
old = "        raise RuntimeError(f'PID {pid} ({comm}) holds the control endpoint of {mount} '\n"
marker = old if old in text else None
seen = "    pid, fields, links = found[0]\n"
assert text.count(seen) == 1
if 'SAW-NOFUSE' not in text:
    text = text.replace(seen, seen + "    if '/dev/fuse' not in links:\n        print('SAW-NOFUSE', file=sys.stderr)\n")
probe = '''        try:
            _st = stat_fields(proc, pid)[0]
            _cl = len((proc/str(pid)/'cmdline').read_bytes())
        except OSError as _e:
            _st, _cl = type(_e).__name__, -1
        print(f"PROBE record={stop_record(mount, pid, None, tmp)} state_now={_st} cmdline_bytes={_cl} "
              f"alive={alive(pid, fields[19], proc)} listening_now={bool(listening(proc, path) & inodes)} "
              f"devfuse_in_snapshot={'/dev/fuse' in links}", file=sys.stderr)
'''
if marker and 'PROBE' not in text:
    text = text.replace(marker, probe + marker)
tool.write_text(text)

work = Path(tempfile.mkdtemp(prefix='k177-repro-', dir=os.environ.get('TMPDIR')))
env = dict(os.environ, EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'c', (1, 2, 3), env)
ballast, stops, bad, saw = [], [0], [], [0]
try:
    for _ in range(int(sys.argv[3])):
        ballast.append(subprocess.Popen([sys.executable, '-c',
            'import os,sys\nf=[os.open("/dev/null",0) for _ in range(900)]\nsys.stdin.read()'], stdin=subprocess.PIPE))
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='2G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    end = time.monotonic() + int(sys.argv[2])

    def loop(w):
        mnt = c.dir/f'mnt-{w}'
        def client(*a):
            return subprocess.run(['bash', str(tree/'scripts/client.sh'), *a], cwd=tree, env=env,
                                  capture_output=True, text=True, timeout=120)
        while time.monotonic() < end and len(bad) < 40:
            s = client(c.ep(1), str(mnt))
            if s.returncode:
                bad.append('start: ' + s.stderr[-600:]); return
            (mnt/f'f{w}').write_bytes(b'x' * 70000)
            r = client('stop', str(mnt))
            stops[0] += 1
            saw[0] += 'SAW-NOFUSE' in r.stderr
            if r.returncode:
                bad.append(r.stdout + r.stderr)
    ts = [threading.Thread(target=loop, args=(w,)) for w in range(8)]
    for t in ts: t.start()
    for t in ts: t.join()
    print(f'stops={stops[0]} failed={len(bad)} found_in_teardown={saw[0]} ballast={len(ballast)}')
    for b in bad:
        print(b)
finally:
    for p in ballast:
        p.kill(); p.wait()
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
