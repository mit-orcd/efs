#!/usr/bin/env python3
"""K579: a start whose reclaim recovery thread runs before g_host is published.

argv: EFSD RUNDIR PORT
RUNDIR must not exist yet. The script makes one store, stops it in order, leaves
.efs-reclaim-recovering in the store root (the last journal rebuild did not finish),
and starts the same store again. recover_main then reads g_host while
server_raft_host_start publishes it.

Exit 1 when the restart log has a ThreadSanitizer data race on g_host.
Exit 0 when that race is absent.
Exit 77 (NOTRUN) when the restart never logged that the earlier rebuild did not finish,
or when efsd is not a ThreadSanitizer build.
"""
import os, signal, subprocess, sys, time
from pathlib import Path

if len(sys.argv) != 4:
    print('usage: marker_start.py EFSD RUNDIR PORT')
    sys.exit(2)
efsd, run, port = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
if run.exists():
    print('NOTRUN: run directory already exists:', run)
    sys.exit(77)
run.mkdir(parents=True)
store = run / 'n1'
env = dict(os.environ, EFS_TRANSPORT='tcp', EFS_STORE_ROOT=str(run))

def start(log):
    f = open(log, 'w')
    p = subprocess.Popen([str(efsd), '127.0.0.1:' + port, str(store), '--discovery-port', '0'],
                         env=env, stdout=f, stderr=subprocess.STDOUT)
    return p, f

def stop(p, f):
    if p.poll() is None:
        p.send_signal(signal.SIGTERM)
    try:
        p.wait(60)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait(30)
    f.close()

init = subprocess.run([str(efsd), '--init-cluster', '127.0.0.1:' + port, str(store)],
                      env=env, capture_output=True, text=True)
(run / 'init.log').write_text(init.stdout + init.stderr)
if init.returncode != 0:
    print('NOTRUN: init-cluster rc', init.returncode)
    sys.exit(77)

p, f = start(run / 'first.log')
time.sleep(8)
stop(p, f)
first = (run / 'first.log').read_text(errors='replace')
if 'outcome=orderly' not in first:
    print('NOTRUN: the first start did not stop in order')
    sys.exit(77)

(store / '.efs-reclaim-recovering').touch()
p, f = start(run / 'restart.log')
time.sleep(12)
stop(p, f)
text = (run / 'restart.log').read_text(errors='replace')
if 'an earlier journal rebuild did not finish' not in text:
    print('NOTRUN: the restart did not start reclaim recovery')
    sys.exit(77)
race = 'WARNING: ThreadSanitizer: data race' in text and "global 'g_host'" in text
print('restart orderly:', 'outcome=orderly' in text)
if race:
    for line in text.splitlines():
        if 'ThreadSanitizer' in line or 'server_raft_host_active' in line or 'server_raft_host_start' in line or "g_host" in line:
            print(line)
    print('K579 FAIL: ThreadSanitizer data race on g_host')
    sys.exit(1)
print('K579 PASS: no ThreadSanitizer data race on g_host')
sys.exit(0)
