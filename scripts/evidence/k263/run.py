#!/usr/bin/env python3
"""K263 step 2: drive a private four-member cluster from the operator machine.

  run.py CONF up                  start the members, mkfs, write the file
  run.py CONF place GROUP NODE    move a metadata leader
  run.py CONF run LABEL [ENV]     three timed reads, probe logs of the first (ENV: for efs-fuse, K263_TARGET=2,
                                  K263_SKIP=1). MOUNT=<node> in run.py's own environment: the member the mount names
  run.py CONF window N MAX        N GETCHUNKS of MAX records straight to member 2 (efs-mgmt), member spans only
  run.py CONF down                stop what this script started and remove its directories

CONF is a JSON file: {"ssh": [argv prefix], "members": [4 hosts], "ips": [4 addresses], "client": host,
"tree": built tree on every host (probe.py applied, or not for a baseline), "root": per-host run directory under /tmp,
"env": "EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2", "port": 19600, "gib": 10, "out": local directory for the logs}.
The same host and address may appear four times (loopback); member i listens on port+i."""
import json, os, subprocess, sys, time
from pathlib import Path

conf = json.loads(Path(sys.argv[1]).read_text())
M, IP, C = conf['members'], conf['ips'], conf['client']
T, R, ENV = conf['tree'], conf['root'], conf.get('env', '')
EP = ['%s:%d' % (IP[i], conf['port'] + i) for i in range(4)]
MGMT = '%s %s/efs-mgmt' % (ENV and 'env ' + ENV, T)


def sh(host, script, check=True, binary=False):
    p = subprocess.run(conf['ssh'] + [host, 'bash -s'], input=script.encode(), capture_output=True)
    out = p.stdout if binary else p.stdout.decode(errors='replace') + p.stderr.decode(errors='replace')
    if check and p.returncode:
        sys.exit('%s rc=%d\n%s\n%s' % (host, p.returncode, script, p.stderr.decode(errors='replace')[-3000:]))
    return out


def leaders():
    return sh(C, '%s status %s | grep -E "leaders:|leads" ' % (MGMT, EP[0]))


def mount(extra=''):
    sh(C, '''mkdir -p {r}/mnt
nohup env {e} {x} {t}/efs-fuse {ep} {r}/mnt -f >>{r}/client.log 2>&1 </dev/null &
echo $! >{r}/client.pid
for i in $(seq 100); do mountpoint -q {r}/mnt && exit 0; read -t 0.2 <> <(:) || true; done
tail -20 {r}/client.log >&2; exit 1'''.format(r=R, e=ENV, x=extra, t=T, ep=EP[int(os.environ.get('MOUNT', 1)) - 1]))


def umount():
    sh(C, '''mountpoint -q {r}/mnt && fusermount3 -u {r}/mnt
p=$(cat {r}/client.pid); for i in $(seq 100); do kill -0 $p 2>/dev/null || exit 0; read -t 0.2 <> <(:) || true; done
echo "efs-fuse $p still runs" >&2; exit 1'''.format(r=R))


cmd = sys.argv[2]
if cmd == 'up':
    for i in range(4):
        join = '' if i == 0 else '--join %s --listen' % EP[0]
        sh(M[i], '''mkdir -p {r}
test ! -e {r}/n{n} || exit 1
nohup env {e} {t}/efsd {j} {ep} {r}/n{n} --quota 40G --discovery-port 0 >>{r}/n{n}.log 2>&1 </dev/null &
echo $! >{r}/n{n}.pid; read -t 1 <> <(:) || true; kill -0 $(cat {r}/n{n}.pid)'''.format(r=R, n=i + 1, e=ENV, t=T, j=join, ep=EP[i]))
    sh(C, 'mkdir -p %s' % R)
    for left in range(40, -1, -1):  # the members may still be joining
        out = sh(C, '%s raft-mkfs %s || true' % (MGMT, EP[0]))
        if 'rc=0 ' in out:
            break
        if not left:
            sys.exit(out)
        time.sleep(0.5)
    print(out)
    mount()
    print(sh(C, '''dd if=/dev/urandom of={r}/mnt/k263.dat bs=1M count={n} conv=fsync iflag=fullblock 2>&1 | tail -1
stat -c 'ino=%i size=%s' {r}/mnt/k263.dat'''.format(r=R, n=conf['gib'] * 1024)))
    umount()
    print(leaders())
elif cmd == 'place':
    group, node = sys.argv[3], int(sys.argv[4])
    for _ in range(50):
        now = leaders()
        led = None
        for line in now.splitlines():
            if 'group %s (term' % group in line:
                led = int(line.split()[1].rstrip(':'))
        if led == node:
            break
        if led:
            print(sh(C, '%s raft-step-down %s %s %d' % (MGMT, EP[led - 1], group, node), check=False))
        time.sleep(0.2)
    print(leaders())
elif cmd == 'run':
    label, extra = sys.argv[3], ' '.join(sys.argv[4:])
    out = Path(conf['out']) / label
    out.mkdir(parents=True, exist_ok=True)
    hosts = sorted(set(M + [C]))
    report = ['label=%s efs-fuse env=%s mount names node %s client=%s members=%s' % (label, extra or 'none', os.environ.get('MOUNT', '1'), C, ','.join(M))]
    report += ['%s: %s' % (h, sh(h, 'uptime; ps -eo user,pcpu,comm --sort=-pcpu | head -4 | tail -3').strip()) for h in hosts]
    report.append(leaders())
    mount(extra)
    read = 'dd if={r}/mnt/k263.dat of=/dev/null bs=1M iflag=fullblock 2>&1 | tail -1'.format(r=R)
    report.append('warm ' + sh(C, "stat -c ino=%%i %s/mnt/k263.dat; %s" % (R, read)))
    for i in range(4):
        sh(M[i], ': >%s/n%d.log' % (R, i + 1))
    sh(C, ': >%s/client.log' % R)
    for k in range(3):
        report.append('run%d %s' % (k + 1, sh(C, read).strip()))
        if k == 0:  # the probe logs of the first timed read
            (out / 'client.log').write_bytes(sh(C, 'grep -ao "k263[cpvg] .*" %s/client.log || true' % R, binary=True))
            for i in range(4):
                (out / ('n%d.log' % (i + 1))).write_bytes(sh(M[i], 'grep -ao "k263s .*" %s/n%d.log || true' % (R, i + 1), binary=True))
    umount()
    report.append(leaders())
    here = Path(__file__).parent
    report.append(subprocess.run([sys.executable, str(here / 'analyze.py'), str(out / 'client.log')]
                                 + [str(out / ('n%d.log' % i)) for i in range(1, 5)], capture_output=True, text=True).stdout)
    text = '\n'.join(report)
    (out / 'summary.txt').write_text(text)
    print(text)
elif cmd == 'window':
    n, mx = int(sys.argv[3]), int(sys.argv[4])
    for i in range(4):
        sh(M[i], ': >%s/n%d.log' % (R, i + 1))
    mount()
    ino = sh(C, 'stat -c %%i %s/mnt/k263.dat' % R).split()[0]
    umount()
    sh(C, 'for i in $(seq 0 %d); do %s raft-getchunks %s %s $((i*64+%d)) >/dev/null || exit 1; done' % (n - 1, MGMT, EP[1], ino, 64 - mx))
    rows = [dict(f.split('=', 1) for f in line.split()[1:]) for line in sh(M[1], 'grep -ao "k263s .*" %s/n2.log' % R).splitlines()]
    rows = [r for r in rows if r['n'] == str(mx)]
    for f in ('total', 'a1', 'c1', 'c2', 'a2'):
        v = [int(r[f]) / 1000 for r in rows]
        print('records=%d calls=%d %s mean %.1f us' % (mx, len(v), f, sum(v) / len(v)))
    v = [sum(int(x.split(':')[3]) for x in r['proofs'].split(',') if x) / 1000 for r in rows]
    print('records=%d calls=%d proofs mean %.1f us' % (mx, len(v), sum(v) / len(v)))
elif cmd == 'down':
    sh(C, 'mountpoint -q %s/mnt && fusermount3 -u %s/mnt || true' % (R, R), check=False)
    for i in range(4):
        sh(M[i], '''p=$(cat {r}/n{n}.pid 2>/dev/null) || exit 0
test "$(readlink /proc/$p/exe 2>/dev/null)" = "$(readlink -f {t}/efsd)" && kill $p
for i in $(seq 200); do kill -0 $p 2>/dev/null || break; read -t 0.2 <> <(:) || true; done
test ! -d {r}/n{n} || if [ -x ~/bin/edelete ]; then ~/bin/edelete --force --delete {r}/n{n}; else rm -rf {r}/n{n}; fi
rm -f {r}/n{n}.log {r}/n{n}.pid'''.format(r=R, n=i + 1, t=T), check=False)
    for h in sorted(set(M + [C])):
        print(h, sh(h, 'rm -f %s/client.log %s/client.pid; rmdir %s/mnt %s 2>/dev/null; ls -d %s 2>/dev/null || true' % ((R,) * 5), check=False))
else:
    sys.exit(__doc__)
