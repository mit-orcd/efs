#!/usr/bin/env python3
"""K102 join red 4: a block that fails validation on its first read must stop what damaged_row stops.

Three loopback efsd; member 1 leads group A, member 3 leads group B and is the one damaged. A file in A is made, then
enough others that member 3 has its inode row in a segment. Member 3 is stopped, the data block holding that row is
overwritten, it starts again and takes B's lead back. A chmod of the file through member 1 makes member 3's apply read
the block: group A halts there ("damaged KV store").
PASS: member 3 no longer serves group B as its leader (a CREATE sent to it is refused, or it does not lead B), and its
reclaim deleter keeps a segment file it has accepted for deletion: an unreadable block is a failed store.
With the argument "row" the damage is a stored row that does not decode, which is NOT a failed store: only group A halts
(member 3 does not serve it), B stays served and the deleter removes the file. "leads" is the K545 step-down arm.
"rebuild" is "leads" followed by K548: the member is brought back with `efsd --rebuild-kv`.
No mount. NOTRUN states exit 2.
Before member 3 is stopped its compaction must be idle: as many merges ended as started, and no new start for 6 s. L0 may
rest at the trigger or above (without a file that spans ranges a merge needs a range with two L0 files, the 1/8 rule or
the byte cap), so no L0 count is asked. A merge that reads the damaged block after the restart is a named NOTRUN.
K102_FORCE_COMPACT=1 makes that happen.
"""
import datetime, hashlib, os, re, resource, signal, struct, subprocess, sys, time
import k102_cluster as h
from k102_cluster import ask, GCSEG

ROW = sys.argv[1:] == ['row']
REBUILD = sys.argv[1:] == ['rebuild']
LEADS = REBUILD or sys.argv[1:] == ['leads']   # member 3 applies the unreadable row of A while it leads B
BOUND_S = 10.0
# The halt's own step-down is an election line: without this it is dropped when another came 48 ms earlier.
env = {'EFS_FAULT_MEMTABLE_BYTES': str(1 << 20), 'EFS_FAULT_RAFT_ELECT_LOG': '1'}   # segments after a few thousand files
MAX_FILES = 20000
L0_TRIGGER = 4                # KV_LSM_L0_DEFAULT: at this many L0 files the compactor merges
FORCE = os.environ.get('K102_FORCE_COMPACT') == '1'


BACK = 'efsd --rebuild-kv STORAGE'


def said(pattern):
    """Member 3's lines of its last start that match."""
    return [x for x in t.c.last_run(3).splitlines() if re.search(pattern, x)]


def rebuild_and_check(what):
    (mdraft / 'kv.damaged').rename(mdraft / f'kv.damaged.{what}') if (mdraft / 'kv.damaged').exists() else None
    r = subprocess.run([str(h.ROOT / 'efsd'), '--rebuild-kv', str(t.c.dir / 'n3')], capture_output=True, text=True,
                       timeout=120 * h.k.SLOW)
    assert r.returncode == 0, f'{what}: {r.stderr}'
    t.restart(3, extra_env=env)
    end = time.monotonic() + 120 * h.k.SLOW
    while not all(f'import installed group={g} ' in t.c.last_run(3) for g in (0, 2)):
        assert time.monotonic() < end, f'{what}: no image\n{t.c.last_run(3)[-3000:]}'
        t.c.check_alive()
        time.sleep(0.2)
    h.k.assert_replicas_identical(t.c, nodes=[1, 2, 3])
    print(f'K548 {what}: rebuilt; images installed for both groups; key digests equal at the three members')


def refused(pattern):
    """Start member 3, which must exit; its line that matches pattern."""
    t.restart(3, extra_env=env)
    t.c.expect_exit(3)
    t.c.wait_log(3, pattern, timeout=60)
    t.c.procs[3].wait(timeout=60 * h.k.SLOW)
    line = said(pattern)[0]
    print(line[:300])
    return line


def no_room(dirs):
    """K548, argument "full": member 3 is started where no file can grow (a file size limit of 0, standing for a full
    drive; its stderr is a pipe). It says why it cannot start, and the next start with room finds the store it had."""
    def limit():
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    mdraft = t.c.dir / 'n3' / 'mdraft'

    def stored():
        return {str(p.relative_to(mdraft)): (p.stat().st_size, len(p.read_bytes().rstrip(b'\0')),
                                             hashlib.sha256(p.read_bytes()).hexdigest()[:12])
                for p in sorted(mdraft.rglob('*')) if p.is_file()}

    shim = t.c.dir / 'noroom.so'
    subprocess.run(['cc', '-shared', '-fPIC', '-o', str(shim), str(h.ROOT / 'tests' / 'k548_noroom.c'), '-ldl'],
                   check=True)
    for n in range(50):
        t.make(1, dirs[0], f'n{n}')
    argv = list(t.c.procs[3].args)
    t.c.stop(3)
    before = stored()
    r = subprocess.run(argv, env=dict(t.c.env, **env), preexec_fn=limit, capture_output=True, text=True,
                       timeout=60 * h.k.SLOW)
    after = stored()
    print(f'no room: rc={r.returncode}')
    print('\n'.join(x[:300] for x in r.stderr.splitlines()[-8:]))
    assert r.returncode == 1 and 'kv_lsm_open' not in r.stderr and after == before, sorted(before.items() ^ after.items())
    # the KV directory alone without room: the start gets as far as the KV engine
    r = subprocess.run(argv, env=dict(t.c.env, **env, LD_PRELOAD=str(shim), K548_NOROOM=str(mdraft / 'kv')),
                       capture_output=True, text=True, timeout=60 * h.k.SLOW)
    print(f'kv without room: rc={r.returncode}')
    print('\n'.join(x[:400] for x in r.stderr.splitlines() if 'noroom' in x or 'kv_lsm' in x))
    assert r.returncode == 1 and re.search('kv_lsm_open .* failed; refusing to start. Check the data drive and its free '
                                           'space first; if the KV store is damaged, run ' + BACK, r.stderr), r.stderr
    after = stored()
    print('changed (size, bytes before the zero tail, hash):',
          {k: (before.get(k), after.get(k)) for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)})
    t.restart(3, extra_env=env)      # with room again
    t.make(1, dirs[0], 'back')
    h.k.assert_replicas_identical(t.c, nodes=[1, 2, 3])
    print('with room: member 3 started on the same store; key digests equal at the three members')
    print('PASS test_k102_join_bad_block full')


def key_places(key):
    """(segment path, block offset, block length) of each data block, not a segment's first, that holds the row's key.

    A segment ends with its index, [klen u32][first key][offset u64][length u32] per block, and a 32-byte footer whose
    first word is the index's offset (as tests/test_k507_damaged_member.py reads it)."""
    for s in sorted((t.c.dir / 'n3').rglob('*.sst')):
        try:
            data = s.read_bytes()
        except FileNotFoundError:   # compaction removed it under the scan (member 3 is still up)
            continue
        index_at = struct.unpack('<Q', data[-32:-24])[0]
        at = data.find(key)
        if not 0 <= at < index_at:
            continue
        pos, end = index_at, 0
        while pos < len(data) - 32:
            klen = struct.unpack('<I', data[pos:pos + 4])[0]
            off, length = struct.unpack('<QI', data[pos + 4 + klen:pos + 16 + klen])
            if off != end:
                break
            end = off + length
            if off and off <= at < end:
                yield s, off, length
            pos += 16 + klen


def l0_seen():
    """L0 files in member 3's last kv-obs line (printed at most every 5 s, when it changed), or None."""
    obs = said(r' kv-obs: ')
    return int(re.search(r' l0=(\d+)', obs[-1]).group(1)) if obs else None


def compaction_first():
    """NOTRUN when a merge read the damaged block before the step under test did."""
    x = said(r'compaction failed \(rc')
    if x:
        notrun(f'compaction read the damaged block before the test did: {x[0][:250]}')


def wait_compaction_idle():
    """Every merge ended and no new one started for 6 s, or NOTRUN. L0 need not be below the trigger: eight ranges with
    one file each and none due by the 1/8 rule leave the compactor with nothing to pick, whatever the count."""
    end, since, seen = time.monotonic() + 120 * h.k.SLOW, None, None
    while True:
        starts = len(said('kv-compact: start'))
        if starts != len(said('kv-compact: end')) or starts != seen:
            since, seen = None, starts
        since = since or time.monotonic()
        if starts == len(said('kv-compact: end')) and time.monotonic() - since >= 6:
            print(f'member 3 before its stop: compaction idle after {starts} merges, l0={l0_seen()}')
            return
        if time.monotonic() > end:
            notrun(f'compaction of member 3 not idle: {starts} merges started: {said("kv-compact: ")[-1:]}')
        time.sleep(0.5)


def stamp(line):
    return datetime.datetime.fromisoformat(line.split()[0].replace('Z', '+00:00')).timestamp()


def served(g, ino):
    """True once the member that leads g now answers a GETATTR of ino. Not a fixed member: one that leads neither group
    while the other of 1 and 2 leads both answers NOT_PRIMARY with that hint, every time."""
    end = time.monotonic() + 30 * h.k.SLOW
    while time.monotonic() < end:
        rid = t.c.leader_placement(1)[g]
        lead = next((i for i in (1, 2) if t.c.node_id(i) == rid), None)
        if lead and t.call(lead, 'getattr', ino)[0] == 0:
            return True
        time.sleep(0.2)
    return False


def leads_after_failed_store():
    """A failed store gives up its lead of the other group at once, takes none back, and the other two serve both."""
    end = time.monotonic() + 10 * h.k.SLOW
    while t.c.node_id(3) in t.c.leader_placement(1).values() and time.monotonic() < end:
        time.sleep(0.05)
    log = t.c.last_run(3).splitlines()
    halt = next(stamp(x) for x in log if 'unreadable block' in x and 'INCOMPATIBLE' in x)
    fails = []
    for g in (b,):     # A was never led here: a leader meets the block in its serve path first
        gone = [x for x in log if f'group={g} leader steps down' in x and stamp(x) >= halt - 0.05]
        ms = (stamp(gone[0]) - halt) * 1000 if gone else None
        print(f'group {g} lead given up {ms} ms after the halt: {gone[0][25:140] if gone else None}')
        if ms is None or ms > 500 * h.k.SLOW:
            fails.append(f'group {g} lead held {ms} ms')
    # Five election timeouts and a transfer aimed at it, per group: no lead, and no reply that names itself.
    me, n, self_named, led = t.c.node_id(3), 0, [], []
    for g, d_g in ((a, d), (b, dirb)):
        other = next(i for i in (1, 2) if t.c.node_id(i) == t.c.leader_placement(1)[g])
        rc, out = h.k.mgmt(t.env, 'raft-step-down', t.c.ep(other), str(g), str(me))
        print(f'transfer of group {g} to member 3: rc={rc} {out.strip()[:100]}')
        t1 = time.monotonic()
        while time.monotonic() - t1 < 5:
            n += 1
            st, primary, _ = t.call(3, 'create', d_g, f'q{n}', 0o100644)
            if st == 7 and primary == me:
                self_named.append((g, n))
            if t.c.leader_placement(1)[g] == me:
                led.append((g, round(time.monotonic() - t1, 2)))
            time.sleep(0.1)
    if self_named: fails.append(f'member 3 named itself {len(self_named)} times')
    if led: fails.append(f'member 3 led again: {led[:3]}')
    for g, d_g in ((a, d), (b, dirb)):      # one write and one read through each group, from the other two
        ino = t.make(1, d_g, 'after')
        ok = served(g, d_g)
        print(f'group {g} from members 1 and 2: created ino={ino}, getattr ok={ok}')
        if not ok: fails.append(f'group {g} not served by the others')
    rc, out = h.k.mgmt(t.env, 'raft-status', t.c.ep(3))
    print('member 3 raft-status:', ' | '.join(x.strip()[:120] for x in out.splitlines() if 'group' in x))
    print(f'member 3 group a (commit, applied)={t.applied(3).get(a)}; member 1 {t.applied(1).get(a)}')
    said = out.count('store failed, not leading, still voting; rebuild from a sound member: efsd --rebuild-kv')
    if said != 2: fails.append(f'raft-status says it for {said} of 2 groups')
    print('PASS' if not fails else f'FAIL {fails}', 'test_k102_join_bad_block leads')
    return 1 if fails else 0


if REBUILD:
    h.cut_logs()
t = h.Three('k102d', extra_env=env)


def notrun(why):
    """Every NOTRUN names the state that made it one."""
    print(f'NOTRUN: {why}; placement {t.c.leader_placement(1)}; (commit, applied) per group: member 1 {t.applied(1)}, member 3 {t.applied(3)}')
    for line in t.c.last_run(3).splitlines()[-15:]:
        print('  member 3:', line[:200])
    sys.exit(2)

try:
    h.k.place_leaders(t.c, 1)
    dirs = t.one_per_group()
    if sys.argv[1:] == ['full']:
        no_room(dirs)
        sys.exit(0)
    a, b = 0, 2
    d, dirb = dirs[a], dirs[b]
    filled = t.fill(dirs) if REBUILD else []
    for n in range(64):   # a row that sorts first sits in a segment's first block, which key_places leaves alone
        if n:             # a file's key follows its directory's shard: try another directory of A
            d = t.make(1, 1, f'h{n}', 0o040755)
            if t.group(d) != a:
                continue
        f = t.make(1, d, f'f{n}')
        key = bytes.fromhex(subprocess.check_output([t.tool, 'key', str(f)], text=True).strip())
        if key[0] >= 2:
            break
    assert t.group(f) == a and key[0] >= 2, key.hex()
    print(f'file ino={f} key={key.hex()}')
    h.k.place_leaders(t.c, 1, groups=(a,))
    if FORCE:     # member 3 keeps its L0 files: its compactor is parked until the restart after the damage
        t.c.stop(3)
        stall = t.c.dir / 'compact.stall'      # the compactor stays parked while this file exists
        stall.touch()
        t.restart(3, extra_env=dict(env, EFS_FAULT_COMPACT_STALL='1', EFS_FAULT_COMPACT_FILE=str(stall)))
        t.c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    if not ROW:
        n = 0
        while not list(key_places(key)):
            if n >= MAX_FILES:
                notrun(f'{n} files and no segment of member 3 holds the row')
            for _ in range(200):
                t.make(1, d, f'p{n}')
                n += 1
        print(f'{n} files made before the row was in a segment')
    while t.applied(3)[a][1] < t.applied(1)[a][0]:
        time.sleep(0.2)
    if FORCE:
        end = time.monotonic() + 120 * h.k.SLOW
        while (l0_seen() or 0) < L0_TRIGGER:
            if time.monotonic() > end or n >= MAX_FILES:
                notrun(f'forced: member 3 did not reach {L0_TRIGGER} L0 files with its compactor parked: l0={l0_seen()}')
            for _ in range(200):
                t.make(1, d, f'q{n}')
                n += 1
        print(f'forced: member 3 has l0={l0_seen()} with its compactor parked')
    elif not ROW:
        wait_compaction_idle()
    t.c.stop(3)
    if ROW:
        t.damage('garble', 3, f)
    else:
        places = list(key_places(key))
        for s, off, length in places:
            with open(s, 'r+b') as out:
                out.seek(off)
                out.write(b'\xff' * length)
        print(f'overwrote the row\'s data block in {len(places)} segment(s): {[(x.name, o, n) for x, o, n in places]}')
    t.restart(3, extra_env=env)
    t.c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    if FORCE:
        t.c.wait_log(3, r'compaction failed \(rc', timeout=60)
    compaction_first()
    try:
        h.k.place_leaders(t.c, 3, groups=(b,))
        h.k.place_leaders(t.c, 1, groups=(a,))
    except AssertionError:
        compaction_first()
        raise
    end = time.monotonic() + 30 * h.k.SLOW
    while t.call(3, 'create', dirb, f'w{time.monotonic_ns()}', 0o100644)[0] != 0:
        compaction_first()
        if time.monotonic() > end:
            notrun('member 3 did not serve group B before the block was read')
        time.sleep(0.2)
    compaction_first()
    if t.c.leader_placement(1)[b] != t.c.node_id(3):
        notrun('member 3 does not lead group B before the block is read')
    end = time.monotonic() + 30 * h.k.SLOW
    while True:
        st, _, out = t.call(1, 'setattr', f, 1, 0o100600)
        if st == 0 or time.monotonic() > end:
            break
        time.sleep(0.2)
    print(f'chmod through member 1: status={st}; member 3 group A (commit, applied)={t.applied(3)[a]}')
    want = rf'group={a} INCOMPATIBLE'
    try:
        t.c.wait_log(3, want if ROW else r'INCOMPATIBLE entry index=\d+ .*unreadable block', timeout=30)
    except AssertionError:
        compaction_first()
        notrun('group A did not halt on member 3')
    for line in t.c.last_run(3).splitlines():
        if 'INCOMPATIBLE' in line or 'does not validate' in line:
            print(line[:200])
            break

    if LEADS:
        rc = leads_after_failed_store()
        if rc or not REBUILD:
            sys.exit(rc)
        bad = t.rebuild(3, dirs, [f, *filled])
        print(f'FAIL {bad}' if bad else 'PASS', 'test_k102_join_bad_block rebuild')
        sys.exit(1 if bad else 0)

    ident, gen = 0x104001, 1
    seg = t.c.dir / 'n3' / 'data' / 'segments' / f'g{b}' / f'{ident & 0xfff:03x}' / f'{ident:016x}.{gen:x}.0'
    seg.parent.mkdir(parents=True, exist_ok=True)
    seg.write_bytes(bytes(8192))

    t0, served = time.monotonic(), True
    n = 0
    while served and time.monotonic() - t0 < BOUND_S * h.k.SLOW:
        n += 1
        st, primary, _ = t.call(3, 'create', dirb, f'z{n}', 0o100644)
        leads = t.c.leader_placement(1)[b] == t.c.node_id(3)
        served = leads and st == 0
        time.sleep(0.2)
    print(f'member 3, CREATE in group B after A halted: status={st} primary={primary}; member 3 leads B: {leads}')

    kind, body = ask(t.c.ports[3], GCSEG, struct.pack('>BBBBIQQ', b, 0, 0, 0, 1, ident, gen))
    print(f'delete accepted by member 3: reply type {kind} {body[:12].hex()}')
    time.sleep(5)
    print(f'segment file still there 5 s after the delete: {seg.exists()}')
    if ROW:     # a malformed row is not a failed store: B stays served
        served = not served
    if ROW:   # member 3 forwards calls for A, so what it refuses shows in its status: A halted, not led, B not halted
        said = h.k.mgmt(t.env, 'raft-status', t.c.ep(3))[1].count('halted: entry or row it cannot apply')
        a_refused = said == 1 and t.c.leader_placement(1)[a] != t.c.node_id(3)
    fails = ([] if not served else ['member 3 ' + ('stopped serving' if ROW else 'still serves') + ' group B']) + \
            ([] if ROW or seg.exists() else ['the deleter removed the file']) + \
            (['the deleter kept the file'] if ROW and seg.exists() else []) + \
            (['group A is not the one halted on member 3'] if ROW and not a_refused else [])
    print('PASS' if not fails else f'FAIL {fails}', 'test_k102_join_bad_block', 'row' if ROW else 'bad-block')
    sys.exit(1 if fails else 0)
finally:
    t.stop()
