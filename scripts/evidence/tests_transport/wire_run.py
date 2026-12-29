#!/usr/bin/env python3
"""Three hosts, a real wire: one member each on fcstor003, 004, 006; mount A on 006, mount B on 004. Run on the controller
(the Mac) with all three hosts checked out: wire_run.py COMMIT12 SRC_DIR rdma|tcp. SRC_DIR holds tests/ of that commit for
the two-client suite. Each step is a screen on its host; its log and rc are in the run directory on the shared home.
Removes nothing; unmounts its own mounts and ends its own daemons."""
import os, subprocess, sys, time

ORCD = '/Users/mike/git/efs/.claude/coord-scripts/orcd'
C, SRC, T = sys.argv[1], sys.argv[2], sys.argv[3]
RUN = 'wire-%s-%s' % (C, T)
HOME = '/home/erbmi1/orcd/scratch/efs'
BASE, CTL = '%s/wire-%s' % (HOME, C), '%s/wire-%s/%s' % (HOME, C, T)
TREE = BASE + '/tree'
# member: (host, its ibs1f0 address, store volume); WIRE_MEMBERS="host,ip,vol host,ip,vol host,ip,vol" names another set
M = dict(enumerate((tuple(x.split(',')) for x in os.environ.get('WIRE_MEMBERS', 'fcstor003,172.16.223.57,/data1/12 '
     'fcstor004,172.16.223.58,/data1/14 fcstor006,172.16.223.60,/data1/12').split()), 1))
A, B = os.environ.get('WIRE_MOUNTS', 'fcstor006 fcstor004').split()  # the two mount hosts
NEW = os.environ.get('WIRE_NEW')  # only the K602, K121 and path cells
MNT = '/tmp/efs/mounts/%s/m' % RUN
PORT = 25140 if T == 'rdma' else 25150
SEED = '%s:%d' % (M[1][1], PORT + 1)
ENV = 'export EFS_TRANSPORT=%s EFS_RDMA_DEV=mlx5_2;' % T
DATA = 'python3 %s/scripts_wire_data.py' % BASE
results = []


def ssh(host, cmd, data=None, timeout=120):
    r = subprocess.run([ORCD, host, cmd], input=data, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def screen(host, name, script):
    rc, out = ssh(host, 'cat > %s/%s.sh && screen -dmS %s-%s bash -c "bash %s/%s.sh > %s/%s.log 2>&1; echo \\$? > %s/%s.rc"'
                  % (CTL, name, RUN, name, CTL, name, CTL, name, CTL, name), data=script)
    assert rc == 0, out


def step(host, name, script, limit, show=12):
    """Run script in a screen on host and wait for it. Returns its rc, None if it did not end in time."""
    screen(host, name, script)
    end = time.time() + limit
    while time.time() < end:
        time.sleep(3)
        rc, out = ssh(host, 'ls %s | grep -qx %s.rc && cat %s/%s.rc' % (CTL, name, CTL, name))
        if rc == 0 and out.strip():
            code = int(out.split()[-1])
            break
    else:
        code = None
    print('STEP %s %s on %s rc=%s' % (T, name, host, code))
    print(ssh(host, 'tail -n %d %s/%s.log | cut -c1-220' % (show, CTL, name))[1].rstrip(), flush=True)
    return code


def cell(name, code):
    results.append((name, code))
    print('CELL %s %s: %s' % (T, name, 'PASS' if code == 0 else 'NOTFINISHED' if code is None else 'FAIL rc=%d' % code), flush=True)


def mount(host, tag, tree=None):
    screen(host, 'mount-' + tag, '%s mkdir -p %s && exec %s/efs-fuse %s %s -f -ofsname=none,subtype=efs-fuse' % (ENV, MNT, tree or TREE, SEED, MNT))
    for _ in range(40):
        time.sleep(1)
        if ssh(host, 'mountpoint -q ' + MNT)[0] == 0:
            return
    raise SystemExit('mount on %s did not come up' % host)


def umount(host):
    print('umount %s rc=%d' % (host, ssh(host, 'fusermount3 -u ' + MNT)[0]))


rc, out = ssh(A, 'mkdir -p %s && ! ls %s | grep -q . && echo fresh' % (CTL, CTL))
assert 'fresh' in out, 'run directory not fresh: ' + out
try:
    for i, (host, ip, vol) in M.items():
        screen(host, 'member%d' % i, 'exec bash %s/scripts_wire_member.sh %s %d %s:%d %s %s/%s/n%d %s' %
               (BASE, CTL, i, ip, PORT + i, SEED, vol, RUN, i, T))
    for _ in range(90):
        time.sleep(2)
        if ssh(A, 'grep -q "raft-host: formed: 3" %s/n1.log' % CTL)[0] == 0:
            break
    else:
        raise SystemExit('cluster did not form')
    mount(A, 'a')
    mount(B, 'b')
    if not NEW:
        cell('posix-core', step(A, 'posix-core', 'cd %s && python3 tests/posix/posix_suite.py %s --suite core' % (TREE, MNT), 1500, 30))
        persist = 'cd %s && python3 tests/posix/posix_persist.py %s --tag wire --phase ' % (TREE, MNT)
        code = step(A, 'persist-prepare', persist + 'prepare', 600)
        if code == 0:
            umount(A)
            mount(A, 'a2')
            code = step(A, 'persist-verify', persist + 'verify', 600)
        cell('durability', code)
        code = step(A, 'two-prepare', 'cd %s && python3 tests/posix/posix_2client.py --prepare %s --parent two' % (TREE, MNT), 300)
        if code == 0:
            umount(B)
            mount(B, 'b2')
            r = subprocess.run([sys.executable, SRC + '/tests/posix/posix_2client.py', '--remote', A, B, '--mnt', MNT, '--parent', 'two',
                                '--ssh', ORCD, '--remote-script-a', TREE + '/tests/posix/posix_2client.py',
                                '--remote-script-b', TREE + '/tests/posix/posix_2client.py'], capture_output=True, text=True, timeout=1800)
            ssh(A, 'cat > %s/two-client.log' % CTL, data=r.stdout + r.stderr)
            print('\n'.join(l[:220] for l in (r.stdout + r.stderr).splitlines() if 'FAIL' in l or 'ERROR' in l or 'pass' in l.lower() and 'fail' in l.lower()))
            code = r.returncode
        cell('posix-2client', code)
        for bs in ('1M', '64K'):
            name = 'big-' + bs
            code = step(A, name + '-write', 'set -o pipefail; %s gen %s 4096 | dd of=%s/%s bs=%s iflag=fullblock conv=fsync' %
                        (DATA, name, MNT, name, bs), 1800, 4)
            if code == 0:
                code = step(B, name + '-read', 'set -o pipefail; w=$(%s sha %s 4096); g=$(dd if=%s/%s bs=%s | sha256sum | cut -d" " -f1); '
                            'echo want $w; echo got $g; ls -l %s/%s; [ $w = $g ]' % (DATA, name, MNT, name, bs, MNT, name), 1800, 6)
            cell('4GiB-' + bs, code)
    code = step(A, 'k401-write', 'set -o pipefail; %s gen k401 1024 | dd of=%s/k401 bs=1M iflag=fullblock conv=fsync' % (DATA, MNT), 900, 3)
    if code == 0 and not NEW:
        screen(A, 'busy', '%s busy %s/other %s/busy-stop' % (DATA, MNT, CTL))
        code = step(B, 'k401-reads', '%s reads %s/k401 k401 1024' % (DATA, MNT), 1800, 10)
        ssh(A, 'touch %s/busy-stop' % CTL)
        time.sleep(10)
        print(ssh(A, 'cat %s/busy.log; ls %s | grep -x busy.rc && cat %s/busy.rc' % (CTL, CTL, CTL))[1].strip())
    if not NEW:
        cell('k401-reads', code)

    # K602: 10,000 kept names listed on mount B while mount A creates and removes others
    code = step(A, 'names', '%s names %s/big 10000' % (DATA, MNT), 1200, 3)
    if code == 0:
        screen(A, 'churn', '%s churn %s/big %s/churn-stop' % (DATA, MNT, CTL))
        code = step(B, 'list', '%s list %s/big 10000 5' % (DATA, MNT), 1800, 8)
        ssh(A, 'touch %s/churn-stop' % CTL)
        time.sleep(10)
        print(ssh(A, 'cat %s/churn.log' % CTL)[1].strip())
    cell('k602-listing', code)

    # K121: fsync()ed chunks on mount A against shrink and grow on mount B
    screen(A, 'twrite', '%s twrite %s/trunc %s' % (DATA, MNT, CTL))
    code = step(B, 'tshrink', '%s tshrink %s/trunc %s' % (DATA, MNT, CTL), 900, 4)
    if code == 0:  # both mounts are compared even when the first one differs
        rcs = [step(host, name, '%s tcheck %s/trunc %s' % (DATA, MNT, CTL), 900, 8) for host, name in ((B, 'tcheck-b'), (A, 'tcheck-a'))]
        code = next((r for r in rcs if r != 0), 0)
    ssh(A, 'touch %s/tr-stop' % CTL)  # ends the writer if the other side failed
    time.sleep(10)
    print(ssh(A, 'cat %s/twrite.log; cat %s/twrite.rc' % (CTL, CTL))[1].strip())
    cell('k121-truncate', code)

    if not NEW:
        # last of the product cells: the restarted member is not checked for catch-up, so nothing that judges content follows it
        code = step(A, 'stopwrite', '%s stopwrite %s/stopped stopped 4096 %s' % (DATA, MNT, CTL), 1800, 6)
        if code == 0:
            code = step(B, 'stopread', 'set -o pipefail; w=$(%s sha stopped 4096); g=$(dd if=%s/stopped bs=1M | sha256sum | cut -d" " -f1); '
                        'echo want $w; echo got $g; [ $w = $g ]' % (DATA, MNT), 1800, 6)
        cell('member-stop-write', code)

    # which paths ran: both mounts again, with the path build's efs-fuse (wire_build.sh): the fault build's K594 send
    # counts and scripts/evidence/k401/count_map.py's read-ahead line, both printed when the mount ends
    for host, tag in ((A, 'paths-a'), (B, 'paths-b')):
        umount(host)
        mount(host, tag, BASE + '/tree-paths')
    code = step(A, 'held-write', 'set -o pipefail; %s gen held 1024 | dd of=%s/held bs=1M iflag=fullblock conv=fsync' % (DATA, MNT), 900, 3)
    if code == 0:
        code = step(B, 'stride', '%s stride %s/k401 k401 1024' % (DATA, MNT), 900, 3)
    for host in (A, B):
        umount(host)
    time.sleep(10)
    lines = ssh(A, 'cd %s && grep -h "fragment sends without copy" mount-paths-a.log; grep -h "efs: map " mount-paths-b.log' % CTL)[1].strip()
    print('PATHS %s K594 (mount A, 1 GiB written) and K401 (mount B, "efs: map <asks dropped> <pulls on a read thread>"):\n%s' % (T, lines))
    if code == 0 and not ('without copy=' in lines and 'efs: map ' in lines and (T != 'rdma' or 'without copy=0 ' not in lines)):
        code = 1
    cell('paths', code)
finally:
    for host in (A, B):
        umount(host)
    ssh(A, 'touch %s/quit' % CTL)
    time.sleep(20)
    print(ssh(A, 'cat %s/pids.log; cd %s; grep -h "transport " n*.log mount-*.log | cut -c1-160' % (CTL, CTL))[1])
    print('RESULTS %s %s' % (T, results))
    print('DONE', T)
