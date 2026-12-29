#!/usr/bin/env python3
"""K548 landing cell: three members and a mount; one member's store has unreadable blocks, it halts, is rebuilt with
`efsd --rebuild-kv`, and leads again, while a program on the mount writes, fsyncs and reads.

Damage as tests/test_k507_damaged_member.py live: the data blocks of member 3's segments are overwritten under the
running member; removing files then makes it read them. The writer is its own process and records what every call returned.

  (no argument)  halt, the command beside the running member, a stop inside the rebuild, rebuild, a second run;
                 then member 3 leads both groups and a fresh mount through it reads every file
  down           the same with member 2 stopped while member 3 is rebuilt and started
  resync         red-before: plain `efs-mgmt raft-resync`, then a restart, must leave member 3 out; then the
                 rebuild from that state, with the same checks as above
"""
import hashlib, json, os, re, struct, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
from k548_cut import build_cut  # noqa: E402

ALL = (1, 2, 3)
MODE = sys.argv[1] if len(sys.argv) > 1 else 'rebuild'
REBUILD = k.root / 'efsd'     # the operator's binary

# Its own process: a driver holding descriptors on the mount stalls its own Popen (K395). One JSON line per call.
WRITER = r'''
import errno, hashlib, json, os, sys, time
d, log, stop = sys.argv[1:]
out = open(log, 'w', buffering=1)
def call(op, name, fn, *a):
    t = time.time()
    try:
        r, e = fn(*a), None
    except OSError as x:
        r, e = None, errno.errorcode.get(x.errno, x.errno)
    out.write(json.dumps({'t': t, 's': round(time.time() - t, 3), 'op': op, 'name': name, 'err': e,
                          'n': len(r) if isinstance(r, bytes) else r if op == 'write' else None}) + '\n')
    return r, e
i = 0
while not os.path.exists(stop):
    name = 'w%05d' % i
    data = hashlib.sha256(name.encode()).digest() * 2048      # 64 KiB
    fd, e = call('open', name, os.open, os.path.join(d, name), os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    if e is None:
        n, we = call('write', name, os.pwrite, fd, data, 0)
        _, se = call('fsync', name, os.fsync, fd)
        got, re_ = call('read', name, os.pread, fd, len(data), 0)
        _, ce = call('close', name, os.close, fd)
        if we is None and se is None and ce is None and n == len(data):
            out.write(json.dumps({'op': 'acked', 'name': name}) + '\n')
            if re_ is None and got != data:
                out.write(json.dumps({'op': 'WRONG', 'name': name, 'len': len(got)}) + '\n')
    i += 1
    time.sleep(0.02)
'''

assert k.fuse_ok(), 'NOTRUN: no FUSE'
work = Path(tempfile.mkdtemp(prefix='efs-k548m-', dir=os.environ.get('TMPDIR')))
env = dict(os.environ)
env['EFS_TRANSPORT'] = k.run_transport(env)
env['EFS_FAULT_MEMTABLE_BYTES'] = str(1 << 20)     # fault efsd: segments after few files (setup only)
plain = {n: v for n, v in env.items() if not n.startswith('EFS_FAULT_')}
c = writer = None
mounts = []


def status(i):
    return k.mgmt(env, 'raft-status', c.ep(i))[1]


def show(i):
    print('\n'.join(x for x in status(i).splitlines() if x.startswith('  group') or 'halted' in x), flush=True)


def groups(i):
    return {int(g): b for g, b in re.findall(r'^  group (\d+) (.*(?:\n    .*)*)', status(i), re.M)}


def matched_past_image():
    """{group: its leader's match for member 3}, for each group in which member 3 has an image (its own snapshot
    point, 0 in a rebuilt store) and the leader has matched it at or past that index. State, not a log line: the
    "import installed" line is printed only by host_snap_import_pump (raft_host.c about 5356); when the leader's repeat of
    the last piece installs the image (host_snap_chunk, raft_host.c 5243) it is not written."""
    peer, mine, got = c.node_id(3) - 1, groups(3), {}
    for g, block in mine.items():      # member 3 itself leads (it may, once it has its image): its own last index
        snap = re.search(r' snap=(\d+)', block)
        last = re.search(r' last=(\d+)', block)
        if 'role=LEADER' in block and snap and last and int(snap[1]) > 0:
            got[g] = int(last[1])
    for i in (1, 2):
        for g, block in groups(i).items():
            snap = re.search(r' snap=(\d+)', mine.get(g, ''))
            match = re.search(rf'peer {peer} .* match=(\d+)', block)
            if 'role=LEADER' in block and snap and match and 0 < int(snap[1]) <= int(match[1]):
                got[g] = int(match[1])
    return got


def body(name):
    return hashlib.sha256(name.encode()).digest() * 128      # 4 KiB


def records():
    return [json.loads(x) for x in (work / 'calls.jsonl').read_text().splitlines()]


def phase(name):
    marks.append((time.time(), name))
    print(f'--- {name}', flush=True)


def rebuild():
    r = subprocess.run([str(REBUILD), '--rebuild-kv', str(c.dir / 'n3')], env=plain, capture_output=True, text=True,
                       timeout=120 * k.SLOW)
    print(f'efsd --rebuild-kv n3: rc={r.returncode} {r.stderr.strip().splitlines()[-1]}', flush=True)
    return r


def unlink_until_halted():
    """Remove old files until member 3 reads a damaged block; returns how many went."""
    gone = 0
    while old:
        for _ in range(100):
            if not old:
                break
            removed.append(old.pop())
            (d / removed[-1]).unlink()
            gone += 1
        if 'damaged KV store' in status(3):
            break
    end = time.monotonic() + 30 * k.SLOW
    while time.monotonic() < end and 'damaged KV store' not in status(3):
        time.sleep(0.2)
    return gone


marks, removed = [], []
try:
    c = k.Cluster(work, 'k548m', list(ALL), env)
    for i in ALL:
        c.start(i, join=1 if i > 1 else None)
    for i in ALL:
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1)
    m = k.Mount(c, 1, 'mnt')
    mounts.append(m)
    d = Path(m.path) / 'd'
    d.mkdir()
    old, segments = [], []
    keep = [f'k{n:04d}' for n in range(200)]      # with content, never removed
    for name in keep:
        (d / name).write_bytes(body(name))
    while len(old) < 30000 and len(segments) < 2:
        for _ in range(250):
            name = f'f{len(old):06d}'
            os.close(os.open(d / name, os.O_WRONLY | os.O_CREAT, 0o644))
            old.append(name)
        segments = sorted((c.dir / 'n3').rglob('*.sst'))
    assert len(segments) >= 2, f'NOTRUN: member 3 wrote {len(segments)} segments after {len(old)} files'
    k.assert_replicas_identical(c, nodes=list(ALL))
    print(f'{len(old)} files; member 3 has {len(segments)} segments')

    (work / 'writer.py').write_text(WRITER)
    writer = subprocess.Popen([sys.executable, str(work / 'writer.py'), str(d), str(work / 'calls.jsonl'),
                               str(work / 'stop')])
    time.sleep(3)
    phase('halt: blocks overwritten under the running member 3')
    damaged = 0
    for s in sorted((c.dir / 'n3').rglob('*.sst')):
        with open(s, 'r+b') as f:      # every data block but the first (it can hold the membership record)
            size = f.seek(0, 2)
            f.seek(size - 32)
            index_at = struct.unpack('<Q', f.read(8))[0]
            assert 0 < index_at < size - 32, (s, index_at, size)
            klen = struct.unpack('<I', (f.seek(index_at), f.read(4))[1])[0]
            first_len = struct.unpack('<I', (f.seek(index_at + 4 + klen + 8), f.read(4))[1])[0]
            f.seek(first_len)
            f.write(b'\xff' * (index_at - first_len))
            damaged += index_at - first_len
    gone = unlink_until_halted()
    halted = 'damaged KV store' in status(3)
    print(f'{damaged} bytes overwritten; {gone} files removed; member 3 halted={halted}')
    if not halted:
        sys.exit(2)
    show(3)
    said = [x for x in c.last_run(3).splitlines() if 'INCOMPATIBLE' in x or 'rebuild-kv' in x]
    print('\n'.join(x[:300] for x in said[:4]))

    time.sleep(10)      # a window in which the writer runs beside the halted member
    if MODE == 'resync':
        phase('raft-resync')
        for g in (0, 2):
            print(f'raft-resync {g}:', k.mgmt(env, 'raft-resync', c.ep(3), str(g))[1].strip(), flush=True)
        time.sleep(30)
        show(3)
        # the resync itself must fail: a restart alone can already leave this member refusing to start
        ran = c.last_run(3)
        assert ('damaged KV store' in status(3) and 'import installed' not in ran
                and 'installed snapshot' not in ran), 'resync healed it'
        print('RESYNC alone: member 3 still halted, no image installed', flush=True)
        phase('restart after resync')
        c.stop(3)
        c.restart(3)
        c.expect_exit(3)      # it may refuse to start on its damaged store
        time.sleep(30)
        up = c.alive(3)
        more = unlink_until_halted() if up else 0
        if up:
            show(3)
        print('\n'.join(x[:250] for x in c.last_run(3).splitlines()
                        if 'INCOMPATIBLE' in x or 'rebuild-kv' in x or 'import installed' in x or 'import failed' in x
                        or 'refus' in x
                        )[:2500])
        still = not up or not c.alive(3) or 'damaged KV store' in status(3)
        print(f'RESYNC + restart: member 3 started={up}, {more} more files removed; still out={still}', flush=True)
        assert still, 'raft-resync and a restart brought member 3 back: no red-before'
        phase('rebuild from there: member 3 stopped')
        c.stop(3)
        assert rebuild().returncode == 0
        phase('member 3 started')
        c.restart(3)
    else:
        r = rebuild()
        assert r.returncode == 1 and 'running efsd' in r.stderr, r.stderr
        argv = list(c.procs[3].args)
        phase('rebuild: member 3 stopped')
        c.stop(3)
        mdraft = c.dir / 'n3' / 'mdraft'
        cut = build_cut(str(work))
        for step in (3, 4):
            assert subprocess.run([cut, str(mdraft), str(step)]).returncode == 7
            r = subprocess.run(argv, env=plain, capture_output=True, text=True, timeout=60 * k.SLOW)
            assert r.returncode == 1 and 'unfinished rebuild' in r.stderr, r.stderr
            print(f'stopped after step {step}: start refused')
        time.sleep(10)      # and one with member 3 away
        assert rebuild().returncode == 0
        r = rebuild()
        assert r.returncode == 1 and 'earlier rebuild' in r.stderr, r.stderr
        if MODE == 'down':
            phase('member 2 stopped, member 3 started')
            c.stop(2)
        else:
            phase('member 3 started')
        c.restart(3)
        if MODE == 'down':
            time.sleep(20)
            show(3)
            phase('member 2 started')
            c.restart(2)
    end = time.monotonic() + 180 * k.SLOW
    first = {}
    while True:     # both groups: past the image and still moving under the writer
        now = matched_past_image()
        if all(g in now and g in first and now[g] > first[g] for g in (0, 2)):
            break
        for g, v in now.items():
            first.setdefault(g, v)
        assert time.monotonic() < end, f'member 3 not caught up: first {first}, now {now}\n' + c.last_run(3)[-3000:]
        c.check_alive()
        time.sleep(0.2)
    print(f'member 3 past its image in both groups: match {now}', flush=True)
    log = c.last_run(3)
    for g in (0, 2):
        led = log.find(f'group={g} became leader')
        # the core's line: every install of a rebuilt member writes it, by either path. A full log mailbox could drop
        # it, and then prints "telemetry: overflow"; so a red here with that line in the log proves nothing.
        had = log.find(f'group={g} resync: installed snapshot')
        assert led < 0 or 0 <= had < led, f'led group {g} before its image'
    time.sleep(3)
    phase('member 3 leads both groups')
    k.place_leaders(c, 3)
    time.sleep(10)
    (work / 'stop').touch()
    writer.wait(timeout=300)
    calls = records()
    acked = [x['name'] for x in calls if x['op'] == 'acked']
    wrong = [x for x in calls if x['op'] == 'WRONG']
    for n, (t0, name) in enumerate(marks):
        t1 = marks[n + 1][0] if n + 1 < len(marks) else 1e12
        inside = [x for x in calls if 't' in x and t0 <= x['t'] < t1]
        errs = {}
        for x in inside:
            if x['err']:
                errs[f"{x['op']}={x['err']}"] = errs.get(f"{x['op']}={x['err']}", 0) + 1
        print(f'CALLS [{name}]: {len(inside)} calls, failed {errs or "none"}, longest '
              f'{max((x["s"] for x in inside), default=0)} s')
    print(f'CALLS total {sum(1 for x in calls if "t" in x)}, files acked (write, fsync, close all good) {len(acked)}, '
          f'wrong reads {len(wrong)}; record {work / "calls.jsonl"}')
    assert not wrong, wrong[:5]
    k.assert_replicas_identical(c, nodes=list(ALL), timeout=120)
    assert 'halted' not in status(3), status(3)
    k.place_leaders(c, 3)
    m.close()
    mounts.remove(m)
    after = k.Mount(c, 3, 'after')      # fresh: nothing cached, and member 3 leads both groups
    mounts.append(after)
    ad = Path(after.path) / 'd'
    bad = [n for n in acked if (ad / n).read_bytes() != hashlib.sha256(n.encode()).digest() * 2048]
    bad += [n for n in keep if (ad / n).read_bytes() != body(n)]
    bad += [n for n in old if (ad / n).read_bytes() != b'']
    back = []
    for n in removed:
        try:
            (ad / n).read_bytes()
            back.append(n)
        except FileNotFoundError:
            pass
    assert not back, ('removed files open again', back[:5])
    print(f'{len(old)} empty files read empty; {len(removed)} removed names give ENOENT')
    listed = set(os.listdir(ad))
    missing = [n for n in acked + keep + old if n not in listed]
    extra = sorted(n for n in listed if n.startswith('f') and n not in set(old))
    print(f'READBACK through member 3 (leader {c.leader_placement(1)}, node {c.node_id(3)}): {len(acked)} acked and '
          f'{len(keep)} kept files with content, {len(old)} empty, {len(bad)} differ, {len(missing)} missing, {len(extra)} removed files listed')
    assert not bad and not missing and not extra, (bad[:5], missing[:5], extra[:5])
    print('PASS test_k548_mounted ' + MODE)
    rc = 0
finally:
    if writer and writer.poll() is None:
        (work / 'stop').touch()
        try:
            writer.wait(timeout=60)
        except subprocess.TimeoutExpired:
            writer.kill()
    for x in mounts:
        x.close()
    if c:
        c.stop_all()
sys.exit(rc)
