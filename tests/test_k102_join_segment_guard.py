#!/usr/bin/env python3
"""K102 join red 2 (K546): PUT_SEGMENT for a missing pack object must not hold its guard for a silent voter.

Three loopback efsd, leaders at member 1. Member 3 is SIGSTOPped: its connections stay open and it says nothing.
Member 1 is sent, for pack objects that do not exist (member 1 and member 2 both hold none: a majority):
  put1 X, then put2 X (same guard), put Y (another segment), delete X and delete Z (GC_SEGMENT_BATCH).
PASS: each is answered within BOUND_S. Member 2's answer already proves the absence, so nothing waits for member 3.
At b626d8c634 put1 waits out the 30 s receive timeout of its pooled connection to member 3 holding X's guard
exclusively. put Y, on another segment, pays only the ~2 s of a new dial; put2 X and delete X cannot pass X's guard
until put1 lets go, and delete Z waits behind delete X (accept takes the guard with the reclaim journal's mutex held).
d051859e2379 answers from member 1's store. A delete asks every voter before it may delete on absence: its ask of
member 3 must be cut at member 3's first failed probe, not sit out the 30 s receive timeout (K546). Green counts
only if member 1 logged that cut, which shows the ask was on a connection to the stopped member. The cut is inside
BOUND_S, so time alone does not show a PUT that waited for member 3: only the two deletes may ask it, so member 1 may
log at most two cuts. Both deletes are accepted on member 2's and its own absence. No mount. NOTRUN states exit 2; the cut not reached exits 77.
Second arm, the rule the cut must keep: it ends only an ask whose member failed the probe. Member 3 alone holds an
ACTIVE object and answers its probes, but its answer is held HOLD_S: the delete must wait for it and be refused.
Third arm (argument "standing", its own command), an ask that starts when member 1 already counts member 3 as having missed a probe, then as down (no cut
fires for a standing verdict): it dials anew, so a stopped member costs the 2 s hello. Then an ask starts while it is marked
and it runs again within the hello's 2 s, holding the object: it is asked, and the delete is refused.
"""
import os, signal, struct, subprocess, sys, threading, time
import k102_cluster as h
from k102_cluster import ask, GCSEG, GEOMETRY, PUT, PUT_REPLY

BOUND_S = 5.0
PACK_OBJECT_READ = 173
HOLD_S = 6.0   # longer than a probe takes to fail (about 4 s), shorter than the receive timeout
ACCEPTED = '010000000000000000000000'


def standing(t, port, delete):
    """[(what, longest seconds, reply bodies, every ask dialled anew)], or None when a verdict never showed."""
    warm = [threading.Thread(target=ask, args=(port, *delete(0x103100 + i))) for i in range(8)]
    for th in warm:
        th.start()
    for th in warm:
        th.join()
    dial, res = 'pack-read dials anew to=2', []
    seen = {m: t.c.log(1).count(m) for m in ('voter node 3 is silent', 'unresponsive \u2014 marked down')}

    def some(what, idents):
        # at once: the pool hands out its lowest free slot and dials if that one is empty, so one ask alone can miss the
        # idle connection that is there
        n, got = t.c.log(1).count(dial), []

        def one(ident):
            start = time.monotonic()
            body = ask(port, *delete(ident))[1][:12].hex()
            got.append((time.monotonic() - start, body))

        ths = [threading.Thread(target=one, args=(i,)) for i in idents]
        for th in ths:
            th.start()
        for th in ths:
            th.join()
        bodies = sorted({body for _, body in got})
        res.append((what, max(took for took, _ in got), ','.join(bodies), t.c.log(1).count(dial) - n >= len(idents)))

    t.c.procs[3].send_signal(signal.SIGSTOP)
    try:
        for (line, n), what, ident in zip(seen.items(), ('after a missed probe', 'after the mark'), (0x102010, 0x102020)):
            end = time.monotonic() + 60 * h.k.SLOW
            while t.c.log(1).count(line) <= n:
                if time.monotonic() > end:
                    return None
                time.sleep(0.05)
            if what == 'after a missed probe':
                time.sleep(2)   # the heartbeat's miss has no log line; it follows this one, at times more than 1 s later
            some(what, range(ident, ident + (1 if what == 'after a missed probe' else 4)))
        # asked while member 3 is still stopped and marked, running again before the hello gives up: the mark was wrong.
        # It holds this object
        n, th = t.c.log(1).count(dial), threading.Thread(target=some, args=('marked wrongly', [0x102009]))
        th.start()
        end = time.monotonic() + 1
        while th.is_alive() and t.c.log(1).count(dial) == n and time.monotonic() < end:
            time.sleep(0.05)
        t.c.procs[3].send_signal(signal.SIGCONT)
        th.join()
    finally:
        t.c.procs[3].send_signal(signal.SIGCONT)
    return res


def slow_holder(t, port, delete, cut):
    """None when the held ask was never made, else the reply body and the cuts it added."""
    ident = 0x102009
    hold, fifo = t.work / 'hold', t.work / 'fifo'
    os.mkfifo(fifo)
    t.c.stop(3)
    t.damage('pack', 3, ident)
    hold.write_text(f'{PACK_OBJECT_READ} -1 0 {fifo}')
    t.restart(3, extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(hold)})
    t.c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    h.k.place_leaders(t.c, 1)
    before, got = t.c.log(1).count(cut), []
    th = threading.Thread(target=lambda: got.append(ask(port, *delete(ident))), daemon=True)
    th.start()
    end = time.monotonic() + 30 * h.k.SLOW
    while 'HOLD_REQUEST_FILE holds type=' not in t.c.log(3):
        if time.monotonic() > end or not th.is_alive():
            return None
        time.sleep(0.05)
    time.sleep(HOLD_S)   # the case itself: a member that answers its probes and is slow
    # answered already and refused: the hold took someone else's ask, this delete never waited on it
    if not th.is_alive() and got and got[0][1][:12].hex() != ACCEPTED:
        with open(fifo, 'wb') as out:
            out.write(b'x')
        return None
    with open(fifo, 'wb') as out:
        out.write(b'x')
    th.join(60 * h.k.SLOW)
    return (got[0][1][:12].hex() if got else None), t.c.log(1).count(cut) - before
t = h.Three('k102b')
try:
    h.k.place_leaders(t.c, 1)
    port = t.c.ports[1]
    zsum = bytes.fromhex(subprocess.check_output([t.tool, 'sum', str(GEOMETRY // 2)], text=True).strip())

    def put(ident):
        return PUT, struct.pack('>BBBBIQQ', 0, 0, 0, 0, GEOMETRY, ident, 1) + zsum + bytes(GEOMETRY // 2)

    def delete(ident):
        return GCSEG, struct.pack('>BBBBIQQ', 0, 0, 0, 0, 1, ident, 1)

    if sys.argv[1:] == ['standing']:
        t.c.stop(3)
        t.damage('pack', 3, 0x102009)
        t.restart(3)
        t.c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        h.k.place_leaders(t.c, 1)
        res = standing(t, port, delete)
        if res is None:
            print('NOTRUN: member 1 never logged member 3 silent, then down')
            sys.exit(77)
        for what, took, body, dials in res:
            print(f'standing verdict, {what}: {took:.1f} s, reply {body}, every ask dialled anew {dials}')
        bad = [w for w, took, body, _ in res if took > BOUND_S * h.k.SLOW or (body == ACCEPTED) == (w == 'marked wrongly')]
        if not bad and not all(r[3] for r in res):
            print('NOTRUN: an ask found no standing verdict')
            sys.exit(77)
        print('FAIL' if bad else 'PASS', f'standing verdict {bad} test_k102_join_segment_guard')
        sys.exit(1 if bad else 0)

    X, Y, Z = 0x102001, 0x102002, 0x102003
    done, t0 = {}, [0.0]
    cut = f'forward-cut rpc={PACK_OBJECT_READ} to=2 why=miss'   # to= is member 3's raft id

    def run(name, after, msg):
        time.sleep(after)   # the order of arrival is what the case is about
        sent = time.monotonic()
        kind, body = ask(port, *msg)
        done[name] = (sent - t0[0], time.monotonic() - sent, kind, body[:12].hex())

    calls = [('put1 X', 0, put(X)), ('put2 X', 1, put(X)), ('put Y', 1, put(Y)),
             ('delete X', 1, delete(X)), ('delete Z', 2, delete(Z))]
    # leave member 1 several idle pooled connections to member 3: a delete asks every voter, and these overlap
    warm = [threading.Thread(target=ask, args=(port, *delete(0x103000 + i))) for i in range(8)]
    for th in warm:
        th.start()
    for th in warm:
        th.join()
    t.c.procs[3].send_signal(signal.SIGSTOP)
    try:
        t0[0] = time.monotonic()
        threads = [threading.Thread(target=run, args=c, daemon=True) for c in calls]
        for th in threads:
            th.start()
        for th in threads:
            th.join(150 * h.k.SLOW)
    finally:
        t.c.procs[3].send_signal(signal.SIGCONT)
    for name, _, _ in calls:
        if name in done:
            sent, took, kind, body = done[name]
            print(f'{name:8s} sent at {sent:5.1f} s, answered after {took:6.1f} s (type {kind}, {body})')
        else:
            print(f'{name:8s} not answered in 150 s')
    if 'put1 X' in done and done['put1 X'][2] != PUT_REPLY:
        print('NOTRUN: member 1 did not answer PUT_SEGMENT with its reply')
        sys.exit(2)
    late = [n for n, _, _ in calls if n not in done or done[n][1] > BOUND_S * h.k.SLOW]
    cuts = t.c.log(1).count(cut)
    refused = [n for n in ('delete X', 'delete Z') if n in done and done[n][3] != '010000000000000000000000']
    if cuts > 2 or refused:
        print(f'FAIL {cuts} asks of member 3 cut (two deletes, at most 2); not accepted: {refused} test_k102_join_segment_guard')
        sys.exit(1)
    if not late and not cuts:
        print(f'NOTRUN: member 1 never logged "{cut}": no delete asked member 3 on a pooled connection')
        sys.exit(77)
    print('PASS' if not late else f'FAIL later than {BOUND_S:.0f} s: {late}', 'test_k102_join_segment_guard')
    if late:
        sys.exit(1)
    slow = slow_holder(t, port, delete, cut)
    if slow is None:
        print('NOTRUN: the delete never waited on a held PACK_OBJECT_READ of member 3')
        sys.exit(77)
    print(f'slow holder: delete reply {slow[0]}, cuts {slow[1]}')
    ok = slow[0] is not None and slow[0] != ACCEPTED and not slow[1]
    print('PASS' if ok else 'FAIL the delete did not wait for the slow holder and refuse', 'slow holder test_k102_join_segment_guard')
    sys.exit(0 if ok else 1)
finally:
    t.stop()
