#!/usr/bin/env python3
"""K263 step 2 (a): one reader on a private four-member RDMA cluster, base client against head client.

  route_rdma.py CONF up [TREE]       start the members (TREE: whose efsd, default base), mkfs and write the file once
  route_rdma.py CONF place G0 G2     move the two metadata leaders to these members
  route_rdma.py CONF measure N       N alternated rounds of base then head: plain dd, strace dd, GETCHUNKS reply wait
  route_rdma.py CONF append N        N alternated rounds of reading 2 GiB of a file a second mount (base) appends 1 MiB
                                     and fsync()s to every 50 ms, once holding it open and once reopening it each time
  route_rdma.py CONF probe TREE      one read with a probe.py build (members must run it: down keep, up TREE): who forwarded
  route_rdma.py CONF down [keep]     stop everything; without keep, remove the stores and the mount directory

CONF is JSON: {"ssh": [argv prefix, gets HOST 'bash -s'], "members": [[host, store dir, ip:port] x4],
"client": host, "work": per-host directory with base/ head/ trees and mnt/, "env": "EFS_TRANSPORT=rdma ...", "gib": 10}.
The mount names member 1. Store directories must not exist before the first up."""
import json, re, statistics, subprocess, sys
from pathlib import Path

conf = json.loads(Path(sys.argv[1]).read_text())
M, C, W, ENV, GIB = conf['members'], conf['client'], conf['work'], conf['env'], conf['gib']
EP = [m[2] for m in M]
MNT, DAT = W + '/mnt', W + '/mnt/k263.dat'
WAIT = 'read -t 0.2 <> <(:) || true'


def sh(host, script, check=True):
    p = subprocess.run(conf['ssh'] + [host, 'bash -s'], input=script, capture_output=True, text=True)
    if check and p.returncode:
        sys.exit('%s rc=%d\n%s\n%s' % (host, p.returncode, script, p.stderr[-3000:]))
    return p.stdout


def mgmt(args, check=True):
    return sh(C, 'env %s %s/base/efs-mgmt %s 2>&1' % (ENV, W, args), check)


def leaders():
    """{group: leader node id} as `status` prints them."""
    out = mgmt('status %s' % EP[0])
    got, node = {}, None
    for line in out.splitlines():
        m = re.match(r'\s*node (\d+)', line)
        if m:
            node = int(m.group(1))
        for g in re.findall(r'group (\d+) \(term', line):
            got[int(g)] = node
    if sorted(got) != [0, 2]:
        sys.exit('cannot read the leaders from:\n' + out)
    return got


def endpoints():
    """{node id: ip:port}: ids follow the cluster's own order, not the member list's."""
    return {int(i): ep for i, ep in re.findall(r'node (\d+): ([\d.]+:\d+)', mgmt('status %s' % EP[0]))}


def mount(tree):
    sh(C, '''nohup env {e} EFS_RPC_PROF=1 {w}/{t}/efs-fuse {ep} {mnt} -f >{w}/client.log 2>&1 </dev/null &
echo $! >{w}/client.pid
for i in $(seq 100); do mountpoint -q {mnt} && exit 0; {wait}; done
tail -20 {w}/client.log >&2; exit 1'''.format(e=ENV, w=W, t=tree, ep=EP[0], mnt=MNT, wait=WAIT))


def umount():
    sh(C, '''mountpoint -q {mnt} && fusermount3 -u {mnt}
p=$(cat {w}/client.pid); for i in $(seq 150); do kill -0 $p 2>/dev/null || exit 0; {wait}; done
echo "efs-fuse $p still runs" >&2; exit 1'''.format(mnt=MNT, w=W, wait=WAIT))


def dd(prefix=''):
    out = sh(C, '%s dd if=%s of=/dev/null bs=1M iflag=fullblock 2>&1 | tail -1' % (prefix, DAT))
    m = re.match(r'(\d+) bytes .* copied, ([\d.]+) s', out)
    assert m and int(m.group(1)) == GIB << 30, out
    return float(m.group(2))


cmd = sys.argv[2]
if cmd == 'up':
    tree = sys.argv[3] if len(sys.argv) > 3 else 'base'
    fresh = False
    for i, (host, store, ep) in enumerate(M):
        join = '' if i == 0 else '--join %s --listen' % EP[0]
        out = sh(host, '''test -d {s} && echo kept || {{ mkdir -p {s} && echo new; }}
nohup env {e} {w}/{t}/efsd {j} {ep} {s} --quota 40G --discovery-port 0 >>{s}.log 2>&1 </dev/null &
echo $! >{s}.pid; read -t 1 <> <(:) || true; kill -0 $(cat {s}.pid)'''.format(s=store, e=ENV, w=W, t=tree, j=join, ep=ep))
        fresh |= 'new' in out
        if fresh:  # one join at a time, so that node ids follow the member list
            for left in range(60, -1, -1):
                if len(re.findall(r'node \d+: ', mgmt('status %s' % EP[0], check=False))) > i:
                    break
                if not left:
                    sys.exit('member %s did not join' % ep)
                sh(C, 'read -t 0.5 <> <(:) || true')
    if fresh:
        for left in range(60, -1, -1):  # the members may still be joining
            out = mgmt('raft-mkfs %s' % EP[0], check=False)
            if 'rc=0 ' in out:
                break
            if not left:
                sys.exit(out)
            sh(C, 'read -t 0.5 <> <(:) || true')
        mount('base')
        print(sh(C, 'dd if=/dev/urandom of=%s bs=1M count=%d conv=fsync iflag=fullblock 2>&1 | tail -1' % (DAT, GIB * 1024)))
        print('sha256 base', sh(C, 'sha256sum %s | cut -c1-16' % DAT).strip())
        umount()
        mount('head')
        print('sha256 head', sh(C, 'sha256sum %s | cut -c1-16' % DAT).strip())
        umount()
    for _ in range(100):
        try:
            print('leaders', leaders())
            break
        except SystemExit:
            sh(C, 'read -t 0.5 <> <(:) || true')
elif cmd == 'place':
    want = {0: int(sys.argv[3]), 2: int(sys.argv[4])}
    for _ in range(60):
        now = leaders()
        if now == want:
            break
        for g in (0, 2):
            if now[g] != want[g]:
                mgmt('raft-step-down %s %d %d' % (endpoints()[now[g]], g, want[g]), check=False)
        sh(C, 'read -t 0.3 <> <(:) || true')
    assert leaders() == want, leaders()
    print('leaders', want)
elif cmd == 'measure':
    rows = []
    print('| run | client | leaders g0,g2 before / after | mount member | GiB/s | read() p50 us | GETCHUNKS n, wait us | load |')
    print('| --- | --- | --- | --- | --- | --- | --- | --- |')
    for k in range(int(sys.argv[3])):
        for tree in ('base', 'head'):
            before = leaders()
            load = sh(C, 'cut -d" " -f1 /proc/loadavg').strip()
            mount(tree)
            dd()
            secs = dd()
            dd('strace -qq -s 0 -T -e trace=read -o %s/read.trace' % W)
            p50 = sh(C, '''grep -E '= %d <' %s/read.trace | sed -E 's/.*<([0-9.]+)>$/\\1/' | sort -n |
awk '{a[NR]=$1} END {if (NR != %d) exit 1; printf "%%d", a[int(NR/2)]*1e6}' ''' % (1 << 20, W, GIB * 1024))
            prof = sh(C, 'grep -ao "getchunks=[0-9]*/[0-9]*" %s/client.log | tail -1' % W).strip()
            umount()
            after = leaders()
            n, us = map(int, prof.split('=')[1].split('/'))
            row = (tree, GIB / secs, int(p50), us / n)
            rows.append(row)
            print('| %d | %s | %d,%d / %d,%d | 1 | %.3f | %d | %d, %.0f | %s |' % (
                k + 1, tree, before[0], before[2], after[0], after[2], row[1], row[2], n, row[3], load), flush=True)
    for tree in ('base', 'head'):
        v = [r for r in rows if r[0] == tree]
        for i, name in ((1, 'GiB/s'), (2, 'p50 us'), (3, 'GETCHUNKS us')):
            x = [r[i] for r in v]
            print('%s %s: median %.3f, range %.3f..%.3f' % (tree, name, statistics.median(x), min(x), max(x)))
elif cmd == 'append':
    f, mnt2 = MNT + '/k263.app', W + '/mnt2'
    writer = '''import os,sys,time
buf = os.urandom(1 << 20)
fd = None
while True:
    fd = os.open(sys.argv[1], os.O_WRONLY | os.O_APPEND) if fd is None else fd
    os.write(fd, buf); os.fsync(fd)
    if sys.argv[2] == "reopen": os.close(fd); fd = None
    time.sleep(0.05)
'''
    sh(C, 'mkdir -p %s; cat >%s/append.py <<"EOF"\n%sEOF' % (mnt2, W, writer))
    mount('base')
    sh(C, 'test -e %s || dd if=/dev/urandom of=%s bs=1M count=2048 conv=fsync iflag=fullblock status=none' % (f, f))
    umount()
    print('| run | writer | client | GiB/s | appends during the read | GETCHUNKS n | load |')
    print('| --- | --- | --- | --- | --- | --- | --- |')
    rows = []
    for how in ('keep', 'reopen'):
        for k in range(int(sys.argv[3])):
            for tree in ('base', 'head'):
                load = sh(C, 'cut -d" " -f1 /proc/loadavg').strip()
                mount(tree)
                sh(C, '''nohup env {e} {w}/base/efs-fuse {ep} {m2} -f >{w}/client2.log 2>&1 </dev/null &
echo $! >{w}/client2.pid
for i in $(seq 100); do mountpoint -q {m2} && break; {wait}; done
nohup python3 {w}/append.py {m2}/k263.app {how} >{w}/append.log 2>&1 </dev/null &
echo $! >{w}/append.pid'''.format(e=ENV, w=W, ep=EP[0], m2=mnt2, how=how, wait=WAIT))
                out = sh(C, '''dd if={f} of=/dev/null bs=1M count=2048 status=none
a=$(stat -c %s {f})
dd if={f} of=/dev/null bs=1M count=2048 iflag=fullblock 2>&1 | tail -1
echo grew $(( ($(stat -c %s {f}) - a) >> 20 ))
kill -0 $(cat {w}/append.pid)'''.format(f=f, w=W))
                prof = sh(C, 'grep -ao "getchunks=[0-9]*/[0-9]*" %s/client.log | tail -1' % W).strip()
                sh(C, '''kill $(cat {w}/append.pid); {wait}; fusermount3 -u {m2}
p=$(cat {w}/client2.pid); for i in $(seq 150); do kill -0 $p 2>/dev/null || exit 0; {wait}; done; exit 1'''.format(
                    w=W, m2=mnt2, wait=WAIT))
                umount()
                secs = float(re.search(r'copied, ([\d.]+) s', out).group(1))
                grew = int(re.search(r'grew (\d+)', out).group(1))
                rows.append((how, tree, 2 / secs))
                print('| %d | %s | %s | %.3f | %d | %s | %s |' % (
                    k + 1, how, tree, 2 / secs, grew, prof.split('=')[-1].split('/')[0], load), flush=True)
    for how in ('keep', 'reopen'):
        for tree in ('base', 'head'):
            x = [r[2] for r in rows if r[:2] == (how, tree)]
            print('%s %s GiB/s: median %.3f, range %.3f..%.3f' % (how, tree, statistics.median(x), min(x), max(x)))
elif cmd == 'probe':
    for host, store, _ in M:
        sh(host, ': >%s.log' % store)
    mount(sys.argv[3])
    dd()
    secs = dd()
    umount()
    print('leaders', leaders(), 'dd %.2f s' % secs)
    print('client GETCHUNKS by member asked:', sh(C, 'grep -ao "k263c .* node=[0-9]*" %s/client.log | sed "s/.* //" | sort | uniq -c' % W))
    ids = {ep: i for i, ep in endpoints().items()}
    for host, store, ep in M:
        print('member %d on %s: GETCHUNKS run, by forward target (-1 = answered here):' % (ids[ep], host),
              sh(host, 'grep -ao "k263s .* to=-\\?[0-9]*" %s.log | sed "s/.* //" | sort | uniq -c' % store, check=False).split())
elif cmd == 'down':
    keep = len(sys.argv) > 3
    sh(C, 'mountpoint -q %s && fusermount3 -u %s || true' % (MNT, MNT), check=False)
    for host, store, _ in M:
        sh(host, '''p=$(cat {s}.pid 2>/dev/null) || exit 0
case "$(readlink /proc/$p/exe 2>/dev/null)" in {w}/*/efsd) kill $p;; esac
for i in $(seq 300); do kill -0 $p 2>/dev/null || break; {wait}; done
kill -0 $p 2>/dev/null && {{ echo "efsd $p still runs" >&2; exit 1; }}
rm -f {s}.pid
test {keep} = 1 || {{ ~/bin/edelete --force --delete {s} >/dev/null && rm -f {s}.log; }}'''.format(
            s=store, w=W, wait=WAIT, keep=int(keep)))
    print('down' + (' (stores kept)' if keep else ''))
else:
    sys.exit(__doc__)
