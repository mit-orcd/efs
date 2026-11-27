#!/usr/bin/env python3
"""Read-only memory sampler beside a soak: sample10.py TREE OUTDIR STOPFILE

Every 10 s, one JSON line per efsd/efs-fuse whose binary is under TREE, in
OUTDIR/samples10.jsonl: time, PID, kernel start time (so instances are
separable), role from the command line, VmRSS, VmHWM, threads, descriptors and
smaps_rollup Anonymous (KiB). Every 300 s, `efs-mgmt raft-status` of members
1-7 (ports 19820-19826) in OUTDIR/raft-status.txt. Ends when STOPFILE exists.
Errors other than a process exiting, and any crash, go to OUTDIR/errors.log."""
import json, os, re, subprocess, sys, time, traceback

tree, out, stop = os.path.realpath(sys.argv[1]), sys.argv[2], sys.argv[3]
samples = open(os.path.join(out, 'samples10.jsonl'), 'a', buffering=1)
raft = open(os.path.join(out, 'raft-status.txt'), 'a', buffering=1)
sys.stderr = open(os.path.join(out, 'errors.log'), 'a', buffering=1)
due = next_raft = time.time()
while not os.path.exists(stop):
    for pid in filter(str.isdigit, os.listdir('/proc')):
        base = '/proc/' + pid
        try:
            exe = os.readlink(base + '/exe')
        except OSError:
            continue  # gone, a kernel thread, or another user's process
        if not exe.startswith(tree + '/') or os.path.basename(exe) not in ('efsd', 'efs-fuse'):
            continue
        try:
            args = open(base + '/cmdline', 'rb').read().decode(errors='replace').split('\0')
            role = next((m[1] for m in (re.search(r'/cluster/(n\d|mnt-[a-z0-9-]+)$', a) for a in args) if m), None)
            if not role:
                continue
            start = int(open(base + '/stat').read().rsplit(')', 1)[1].split()[19])
            status = dict(re.findall(r'^(VmRSS|VmHWM|Threads):\s+(\d+)', open(base + '/status').read(), re.M))
            anon = re.search(r'^Anonymous:\s+(\d+)', open(base + '/smaps_rollup').read(), re.M)
            samples.write(json.dumps(dict(t=round(time.time(), 1), pid=int(pid), start=start, role=role,
                                          rss=int(status['VmRSS']), hwm=int(status['VmHWM']),
                                          threads=int(status['Threads']), fds=len(os.listdir(base + '/fd')),
                                          anon=int(anon[1]))) + '\n')
        except (FileNotFoundError, ProcessLookupError):
            continue  # exited between listing and reading
        except Exception:
            print(time.time(), pid, file=sys.stderr)
            traceback.print_exc()
    if time.time() >= next_raft:
        next_raft += 300
        for node in range(1, 8):
            try:
                r = subprocess.run([tree + '/efs-mgmt', 'raft-status', f'127.0.0.1:{19819 + node}'],
                                   capture_output=True, text=True, timeout=10)
                raft.write(f'== {time.time():.0f} n{node} rc={r.returncode}\n{r.stdout}{r.stderr}')
            except subprocess.TimeoutExpired:
                raft.write(f'== {time.time():.0f} n{node} no answer\n')
    due += 10
    time.sleep(max(0, due - time.time()))
