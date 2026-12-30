#!/usr/bin/env python3
"""K625/D256 red cell: at the last close() on a full store the mount drops the appended bytes that did not fit.
Three members (member 3 at 4 MiB), mounts "owner" and "peer"; an O_APPEND write() returns, its flush is refused.

a  closed: the only descriptor's close() says ENOSPC: the peer keeps the stored size, also after member 3 has room.
b  held:   fsync() and the close() of a dup() say ENOSPC: size and bytes are kept (control); the last close drops.
d  reader: the writer's close() says ENOSPC, a read-only descriptor's close(), the last, returns 0 and drops.
f  then a peer's O_APPEND lands at the old end, and the owner's reopen and O_APPEND behind it.

Exit 0 pass, 1 red, 77 not engaged (write() itself refused, or the flush not refused). By hand on a mount host:
  make -j16 all efsd tests/faults/efsd tests/faults/fullwait-client
  EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k625_refused_append.py
"""
import errno
import fcntl
import os
import re
import signal
import tempfile
import threading
import time
from pathlib import Path

import k33_daemons as k

CHUNK, PART = 128 * 1024, 4096
QUOTA = 4 << 20
WATCH_S = 5  # five passes of the server's 1 s GC loop


def outcome(call, *args):
    try:
        return call(*args), 0
    except OSError as err:
        return None, err.errno


def name_of(err):
    return errno.errorcode.get(err, str(err)) if err else 'ok'


def look(path, old=CHUNK):
    """st_size and the bytes past the old end, as another mount gets them."""
    size = path.stat().st_size
    fd = os.open(path, os.O_RDONLY)
    try:
        return size, os.pread(fd, 2 * PART, old)
    finally:
        os.close(fd)


def stays(path, old=CHUNK):
    """True while st_size is the old one for WATCH_S and no byte is past it."""
    began = time.monotonic()
    while time.monotonic() - began < WATCH_S:
        if path.stat().st_size != old:
            break
        time.sleep(0.1)
    return look(path, old) == (old, b'')


def slot(ino):  # include/efs/common.h efs_ino_lock_slot(ino, OPEN_EDGE_SHARDS)
    m = (1 << 64) - 1
    ino ^= ino >> 33
    ino = ino * 0xff51afd7ed558ccd & m
    ino ^= ino >> 33
    ino = ino * 0xc4ceb9fe1a85ec53 & m
    return (ino ^ ino >> 33) % 64


def cell(cluster, owner, peer, fds, work):
    env = cluster.env
    names = ('closed', 'held', 'reader', 'mid')
    old = {name: CHUNK for name in names}
    old['mid'] = CHUNK - 1000  # the stored end inside a chunk: the drop cuts it, the bytes below stay

    def used():
        rc, reply = k.mgmt(env, 'gc-status', cluster.ep(3))
        match = re.search(r'\bdata_usage_bytes=(\d+)', reply)
        assert not rc and match, reply
        return int(match[1])

    stored = k.payload('k625-stored', CHUNK)
    old.update(again=CHUNK, late=CHUNK, during=CHUNK, rejected=CHUNK)  # reopen before the stripe, held CLOSE, reopen around the drop, pass ended
    # after the ticket rejections
    for name in old:
        fds[name] = fd = os.open(owner.path / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        assert os.pwrite(fd, stored[:old[name]], 0) == old[name]
        os.fsync(fd)
        for _ in range(3):  # the third data call of a mount asks for the cache rights; without them write() stores at once
            assert os.pwrite(fd, stored[:PART], 0) == PART
            os.fsync(fd)
    # An extending pwrite() beside the appends, on a second descriptor without O_APPEND: 'ext' appends first, 'first'
    # does the pwrite() first.
    old['ext'] = CHUNK
    fds['ext'] = os.open(owner.path / 'ext', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    fds['first'] = os.open(owner.path / 'first', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    for name in ('ext', 'first'):
        assert os.pwrite(fds[name], stored, 0) == CHUNK
        os.fsync(fds[name])
        for _ in range(3):
            assert os.pwrite(fds[name], stored[:PART], 0) == PART
            os.fsync(fds[name])
        fds[name + '-p'] = os.open(owner.path / name, os.O_WRONLY)
    # 'order': a flush that holds the file's append stripe while the last release wants to drop; 'near' shares its
    # open-edge stripe.
    old['order'] = CHUNK
    fds['order'] = os.open(owner.path / 'order', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    assert os.pwrite(fds['order'], stored, 0) == CHUNK
    os.fsync(fds['order'])
    for _ in range(3):
        assert os.pwrite(fds['order'], stored[:PART], 0) == PART
        os.fsync(fds['order'])
    want = slot(os.fstat(fds['order']).st_ino)
    for i in range(4000):
        near = owner.path / f'near-{i}'
        os.close(os.open(near, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        if slot(near.stat().st_ino) == want:
            break
    else:
        raise AssertionError('no file on the same open-edge stripe')
    # A second descriptor overwrites below the stored end, unpublished; the pwrite() was accepted, so its bytes stay.
    # 'over': in the chunk that holds the stored end, after the append; 'ovf': the same, reopened while the store is
    # still full; 'ove': in an earlier chunk; 'ovb': before the append (not in `old`: the append may be refused there).
    content, patch_at = {}, {}
    for name, size, at in (('over', CHUNK - 1000, CHUNK - 3000), ('ovf', CHUNK - 1000, CHUNK - 3000),
                           ('ove', 2 * CHUNK - 1000, 1000), ('ovb', CHUNK - 1000, CHUNK - 3000)):
        assert size < (size + CHUNK - 1) // CHUNK * CHUNK < size + PART and at + 300 <= size  # the append crosses
        content[name], patch_at[name] = k.payload(f'k625-{name}-stored', size), at
        fds[name] = os.open(owner.path / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        assert os.pwrite(fds[name], content[name], 0) == size
        os.fsync(fds[name])
        for _ in range(3):
            assert os.pwrite(fds[name], content[name][:PART], 0) == PART
            os.fsync(fds[name])
        fds[name + '-p'] = os.open(owner.path / name, os.O_WRONLY)
        if name != 'ovb':
            old[name] = size
    patches = {name: k.payload(f'k625-{name}-patch', 100) for name in content}
    # Fill member 3 from the peer, so the owner has no refusal to remember and its write() is not refused up front
    # (K176). Large files first, then small ones, each until one is refused.
    for size in (1 << 20, CHUNK, PART):
        for i in range(64):
            fd = os.open(peer.path / f'fill-{size}-{i}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            _, err = outcome(os.write, fd, k.payload(f'fill-{size}-{i}', size))
            if not err:
                _, err = outcome(os.fsync, fd)
            outcome(os.close, fd)
            if err:
                assert err in (errno.ENOSPC, errno.EDQUOT), name_of(err)
                break
        else:
            raise AssertionError(f'64 files of {size} bytes did not fill a member of {QUOTA} bytes')
    print(f'member 3 full: data_usage_bytes={used()} of {QUOTA}', flush=True)

    tails = {name: k.payload(f'k625-{name}', PART) for name in old}
    for name in old:  # all written before any flush: a refused flush is remembered too
        fcntl.fcntl(fds[name], fcntl.F_SETFL, os.O_APPEND)  # the same descriptor, so the mount keeps its rights
        wrote, err = outcome(os.write, fds[name], tails[name])
        print(f'{name}: write()={wrote} {name_of(err)}', flush=True)
        if err or wrote != PART:
            print('NOTRUN: write() itself was refused, the flush was not reached', flush=True)
            return 77
    fds['dup'] = os.dup(fds['held'])
    fds['ro'] = os.open(owner.path / 'reader', os.O_RDONLY)

    results = {}

    def refused(what, call, fd):
        _, err = outcome(call, fd)
        print(f'{what}={name_of(err)}', flush=True)
        return err == errno.ENOSPC

    def check(what, passed):
        results[what] = passed
        print(f'{what}: {"PASS" if passed else "FAIL"}; peer {[(n, (peer.path / n).stat().st_size) for n in names]}',
              flush=True)

    # First, so that its flush is the one that meets the full store and waits its whole budget. An open() that has
    # sampled the file's writeback errors before the drop: the drop is not its loss.
    hold, sampled = work / 'give-back-hold', work / 'open-sampled-hold'
    hold.touch()
    if not refused('during: close()', os.close, fds.pop('during')):
        print('NOTRUN: the flush was not refused ENOSPC', flush=True)
        return 77

    def logged(tag):
        began = time.monotonic()
        while tag not in owner.logp.read_text(errors='replace'):
            assert time.monotonic() - began < 30, f'no {tag}'
            time.sleep(0.05)

    got = {}

    def reopen():
        fd, err = outcome(os.open, owner.path / 'during', os.O_RDONLY)
        got['open'] = name_of(err)
        if not err:
            got['close'] = name_of(outcome(os.close, fd)[1])

    logged('test-give-back-hold')
    sampled.touch()
    opener = threading.Thread(target=reopen)
    opener.start()
    logged('test-open-sampled-hold')
    hold.unlink()
    logged(' give-back ino=')
    sampled.unlink()
    opener.join(60)
    after, err = outcome(os.open, owner.path / 'during', os.O_RDONLY)
    got['later close'] = name_of(err or outcome(os.close, after)[1])
    print(f'during: {got}', flush=True)
    check('open() before the drop: its close() and a later one say ok',
          got == {'open': 'ok', 'close': 'ok', 'later close': 'ok'} and stays(peer.path / 'during'))

    if not refused('held: fsync()', os.fsync, fds['held']) or not refused('held: close(dup)', os.close, fds.pop('dup')):
        print('NOTRUN: the flush was not refused ENOSPC', flush=True)
        return 77
    check('b kept while a descriptor is open (control)',
          stays(peer.path / 'held') and os.fstat(fds['held']).st_size == CHUNK + PART)
    refused('held: last close()', os.close, fds.pop('held'))
    check('b dropped at the last close', stays(peer.path / 'held'))
    stop = int(os.environ.get('K625_STOP', 0))  # K625_STOP=2: that member is stopped for 40 s around this close()
    if stop:
        cluster.procs[stop].send_signal(signal.SIGSTOP)
        cont = threading.Timer(40, cluster.procs[stop].send_signal, (signal.SIGCONT,))
        cont.start()
        began = time.monotonic()
    refusal = refused('closed: close()', os.close, fds.pop('closed'))
    if stop:
        print(f'member {stop} stopped: close() returned after {time.monotonic() - began:.1f} s', flush=True)
        cont.join()
    if not refusal and stop:  # not a case of D256 at close(): say what the release then did
        time.sleep(45)
        said = re.findall(r'give-back[^\n]* ino=4097\b[^\n]*', owner.logp.read_text(errors='replace'))
        size, tail = look(peer.path / 'closed')
        print(f'stopped member: 45 s later the peer sees st_size {size}, appended bytes '
              f'{"there" if tail == tails["closed"] else "not there"}; owner lines {said}', flush=True)
    if not refusal:
        print('NOTRUN: the flush was not refused ENOSPC', flush=True)
        return 77
    check('a dropped at the only close', stays(peer.path / 'closed'))
    if not refused('reader: writer close()', os.close, fds.pop('reader')):
        print('NOTRUN: the flush was not refused ENOSPC', flush=True)
        return 77
    _, err = outcome(os.close, fds.pop('ro'))
    print(f'reader: read-only last close()={name_of(err)}', flush=True)
    check('d read-only last: 0 and dropped', not err and stays(peer.path / 'reader'))
    if not refused('mid: close()', os.close, fds.pop('mid')):
        print('NOTRUN: the flush was not refused ENOSPC', flush=True)
        return 77
    check('mid dropped from inside a chunk', stays(peer.path / 'mid', old['mid']))
    for mount, who in ((peer, 'peer'), (owner, 'owner')):
        check(f'mid: the stored bytes read right, {who}', (mount.path / 'mid').read_bytes() == stored[:old['mid']])

    def lines():
        return re.findall(r'^.*? give-back ino=.*$', owner.logp.read_text(errors='replace'), re.M)

    # A reopen between the last store attempt and the edge stripe: the bytes stay with the mount.
    hold.touch()
    seen = owner.logp.read_text(errors='replace').count('test-give-back-hold')
    if not refused('again: close()', os.close, fds.pop('again')):
        print('NOTRUN: the flush was not refused ENOSPC', flush=True)
        return 77
    began = time.monotonic()
    while owner.logp.read_text(errors='replace').count('test-give-back-hold') == seen:
        assert time.monotonic() - began < 30, 'the releaser never reached the hold'
        time.sleep(0.05)
    before = len(lines())
    fds['again'] = -1
    for flags in (os.O_RDONLY, os.O_RDWR):
        fd, err = outcome(os.open, owner.path / 'again', flags)
        print(f'again: reopen flags={flags}: {name_of(err)}', flush=True)
        if not err:
            fds['again'] = fd
            break
    if fds['again'] < 0:
        del fds['again']
        hold.unlink()
        time.sleep(3)
        print(f'NOTRUN: no reopen on the full store; after it, give-back lines {len(lines()) - before}, peer st_size '
              f'{(peer.path / "again").stat().st_size}', flush=True)
        return 77
    hold.unlink()
    time.sleep(2)
    check('reopen before the stripe: bytes kept, nothing dropped',
          len(lines()) == before and os.fstat(fds['again']).st_size == CHUNK + PART and stays(peer.path / 'again'))
    check('reopen before the stripe: the kept bytes read', os.pread(fds['again'], PART, CHUNK) == tails['again'])
    refused('again: last close()', os.close, fds.pop('again'))
    check('reopen before the stripe: dropped at the next last close', stays(peer.path / 'again'))

    # A pass that ends between the rejections and the CLOSE, then a reopen: the next flush PUTs again.
    ended = work / 'give-back-rejected'
    ended.touch()
    if not refused('rejected: close()', os.close, fds.pop('rejected')):
        print('NOTRUN: the flush was not refused ENOSPC', flush=True)
        return 77
    began = time.monotonic()
    while not (rejected := re.search(r'test-give-back-rejected ino=\d+ rejected=(\d+)', owner.logp.read_text(errors='replace'))):
        assert time.monotonic() - began < 30, 'the pass never reached the rejections'
        time.sleep(0.05)
    fds['rejected'] = os.open(owner.path / 'rejected', os.O_RDONLY)
    ended.unlink()
    print(f'rejected: tickets rejected {rejected[1]}', flush=True)

    more = k.payload('k625-pwrite', PART)
    for name, order in (('ext', 'append, then pwrite()'), ('first', 'pwrite(), then append')):
        if name == 'first':
            fcntl.fcntl(fds[name], fcntl.F_SETFL, os.O_APPEND)
        wrote, err = outcome(os.pwrite, fds[name + '-p'], more, CHUNK + 3 * PART)
        print(f'{order}: extending pwrite()={wrote} {name_of(err)}', flush=True)
        if name == 'first':
            appended, aerr = outcome(os.write, fds[name], more)
            print(f'{order}: O_APPEND write()={appended} {name_of(aerr)}', flush=True)
        for fd in (name + '-p', name):
            print(f'{order}: close()={name_of(outcome(os.close, fds.pop(fd))[1])}', flush=True)
        time.sleep(2)
        ino = (peer.path / name).stat().st_ino
        lines_of = re.findall(rf'give-back[^\n]* ino={ino}\b[^\n]*', owner.logp.read_text(errors='replace'))
        print(f'{order}: peer st_size={(peer.path / name).stat().st_size}; give-back lines {lines_of}', flush=True)
        if name == 'ext':
            check('the extending pwrite() after an unpublished append is refused, so the drop has none of its bytes',
                  err == errno.ENOSPC and stays(peer.path / name))
        else:
            check('no append is staged over an unpublished pwrite(), so nothing is dropped',
                  not lines_of or bool(err))

    def overwrite(name):
        wrote, err = outcome(os.pwrite, fds[name + '-p'], patches[name], patch_at[name])
        print(f'{name}: overwrite below the stored end={wrote} {name_of(err)}', flush=True)

    def close_both(name):
        ino = os.fstat(fds[name]).st_ino
        for fd in (name + '-p', name):
            print(f'{name}: close()={name_of(outcome(os.close, fds.pop(fd))[1])}', flush=True)
        return ino

    def given(name, ino):  # its release is over before the next arm's holds: they would catch it
        began = time.monotonic()
        while not (line := re.search(rf' give-back ino={ino} ', owner.logp.read_text(errors='replace'))):
            if time.monotonic() - began > 120:
                break
            time.sleep(0.1)
        print(f'{name}: give-back line={bool(line)} after {time.monotonic() - began:.1f} s', flush=True)

    for name in ('over', 'ovf', 'ove'):
        overwrite(name)
        given(name, close_both(name))
    overwrite('ovb')
    fcntl.fcntl(fds['ovb'], fcntl.F_SETFL, os.O_APPEND)
    wrote, err = outcome(os.write, fds['ovb'], k.payload('k625-ovb', PART))
    print(f'ovb: O_APPEND write() after the overwrite={wrote} {name_of(err)}', flush=True)
    ovb_ino = close_both('ovb')

    # A flush takes the append stripe and then waits for the publication slot: the releaser must not hold the slot and
    # wait for the stripe.
    def count(tag):
        return owner.logp.read_text(errors='replace').count(tag)

    def until(tag, n):
        began = time.monotonic()
        while count(tag) < n:
            assert time.monotonic() - began < 30, f'no {tag}'
            time.sleep(0.05)

    stripe = work / 'flush-stripe-hold'
    held = count('test-give-back-hold')
    hold.touch()
    if not refused('order: close()', os.close, fds.pop('order')):
        print('NOTRUN: the flush was not refused ENOSPC', flush=True)
        return 77
    until('test-give-back-hold', held + 1)
    stripe.touch()
    cut = {}
    truncating = threading.Thread(
        target=lambda: cut.update(err=name_of(outcome(os.truncate, owner.path / 'order', CHUNK + PART)[1])))
    truncating.start()
    until('test-flush-stripe-hold', 1)
    hold.unlink()
    time.sleep(1)
    opened = {}

    def open_near():
        t0 = time.monotonic()
        fd, err = outcome(os.open, near, os.O_RDONLY)
        opened.update(s=time.monotonic() - t0, err=name_of(err))
        if not err:
            os.close(fd)

    opening = threading.Thread(target=open_near)
    opening.start()
    opening.join(5)
    in_time = not opening.is_alive()
    stripe.unlink()
    opening.join(120)
    truncating.join(120)
    print(f'order: open() on the same edge stripe returned while the flush held the stripe={in_time}, {opened}; '
          f'truncate() {cut}', flush=True)
    check('a release waits for no append stripe', in_time and opened.get('err') == 'ok')

    # The first CLOSE that gives back is held by the members; the peer appends meanwhile.
    busy = work / 'give-back-busy'
    busy.touch()
    if not refused('late: close()', os.close, fds.pop('late')):
        print('NOTRUN: the flush was not refused ENOSPC', flush=True)
        return 77
    check('held CLOSE: the peer keeps the stored size', stays(peer.path / 'late'))

    # Still full: a reopen's open() or fsync() must not say ok while the overwrite is unsaved.
    fd, err = outcome(os.open, owner.path / 'ovf', os.O_WRONLY)
    synced = closed = None
    if not err:
        _, synced = outcome(os.fsync, fd)
        _, closed = outcome(os.close, fd)
    stored_yet = (peer.path / 'ovf').read_bytes() != content['ovf']
    print(f'ovf: reopened on the full store, open()={name_of(err)} fsync()={name_of(synced)} close()={name_of(closed)}; '
          f'the other mount sees a change={stored_yet}', flush=True)
    check('ovf: on the full store the kept overwrite is not said to be stored', stored_yet or bool(err or synced))
    ro, ro_err = outcome(os.open, owner.path / 'ovf', os.O_RDONLY)
    ro_synced = None
    if not ro_err:
        _, ro_synced = outcome(os.fsync, ro)
        outcome(os.close, ro)
    stored_yet = (peer.path / 'ovf').read_bytes() != content['ovf']
    print(f'ovf: O_RDONLY open()={name_of(ro_err)} fsync()={name_of(ro_synced) if not ro_err else "not reached"}; '
          f'the other mount sees a change={stored_yet}', flush=True)
    check('ovf: on the full store fsync() of a read descriptor does not say ok for unsaved bytes',
          stored_yet or bool(ro_err or ro_synced))

    cluster.stop(3)
    cluster.start(3, quota='1G')
    cluster.wait_members([1, 2, 3], 3)

    said_by_peer = {}
    add = k.payload('k625-meanwhile', PART)

    def append():
        t0 = time.monotonic()
        fd = os.open(peer.path / 'late', os.O_WRONLY | os.O_APPEND)
        wrote, err = outcome(os.write, fd, add)
        _, flushed = outcome(os.close, fd)
        said_by_peer.update(wrote=wrote, err=name_of(err), close=name_of(flushed), s=time.monotonic() - t0)

    thread = threading.Thread(target=append)
    thread.start()
    thread.join(45)  # past the 30 s an append waits for a standing reservation
    waiting = thread.is_alive()
    size_held = (peer.path / 'late').stat().st_size
    busy.unlink()
    thread.join(60)
    print(f'held CLOSE: peer append waiting after 45 s={waiting}, then {said_by_peer}, size while held {size_held}',
          flush=True)
    size, tail = look(peer.path / 'late')
    check('held CLOSE released: the peer append lands at the old end or said why not',
          not thread.is_alive() and ((size, tail) == (CHUNK + PART, add) if said_by_peer.get('err') == 'ok'
                                     else (size, tail) == (CHUNK, b'')))
    if said_by_peer.get('err') != 'ok':  # once the CLOSE is answered the next append lands at the old end
        said_by_peer.clear()
        append()
        check('held CLOSE answered: a new peer append lands at the old end',
              said_by_peer.get('err') == 'ok' and look(peer.path / 'late') == (CHUNK + PART, add))
    began = time.monotonic()
    while time.monotonic() - began < 30 and any((peer.path / n).stat().st_size == old[n] for n in names):
        time.sleep(1)
    for name in names:
        check(f'{name}: still so after member 3 has room', look(peer.path / name, old[name]) == (old[name], b''))

    landed = True
    end = b''
    for mount, what in ((peer, 'peer'), (owner, 'owner reopened')):
        data = k.payload(f'k625-after-{what}', PART)
        fd = os.open(mount.path / 'closed', os.O_WRONLY | os.O_APPEND)
        wrote, err = outcome(os.write, fd, data)
        _, flushed = outcome(os.close, fd)
        end += data
        size, tail = look(peer.path / 'closed')
        print(f'{what}: O_APPEND write()={wrote} {name_of(err)}, close()={name_of(flushed)}, peer st_size={size}',
              flush=True)
        landed = landed and not err and not flushed and (size, tail) == (CHUNK + len(end), end)
    check('f later appends land at the old end', landed)

    # Again, with room: the overwrite and the bytes written after the reopen must all land, and nothing may answer EIO.
    time.sleep(2)
    for name in ('over', 'ovf', 'ove', 'ovb'):
        base, at, patch = content[name], patch_at[name], patches[name]
        patched = base[:at] + patch + base[at + len(patch):]
        seen = (peer.path / name).read_bytes()
        print(f'{name}: before the reopen the peer sees st_size={len(seen)}, overwrite there={seen == patched}', flush=True)
        said_over = {}
        fd, said_over['open'] = outcome(os.open, owner.path / name, os.O_WRONLY)
        first, second = k.payload(f'k625-{name}-1', PART), k.payload(f'k625-{name}-2', PART)
        end = len(base)
        if fd is not None:
            # First a write that stays in the first chunk: the append that crossed into the next one listed a unit of
            # both, its member there is dropped, and nothing may have written that chunk again before this fsync().
            low = k.payload(f'k625-{name}-low', 100)
            said_over['pwrite-low'] = outcome(os.pwrite, fd, low, at + 200)[1]
            said_over['fsync-low'] = outcome(os.fsync, fd)[1]
            patched = patched[:at + 200] + low + patched[at + 300:]
            stored_low = (peer.path / name).read_bytes()[:len(base)] == patched
            check(f'{name}: the first fsync() after the reopen stores a write of the first chunk alone',
                  not said_over['pwrite-low'] and not said_over['fsync-low'] and stored_low)
            said_over['pwrite'] = outcome(os.pwrite, fd, first, end)[1]
            app, said_over['open-append'] = outcome(os.open, owner.path / name, os.O_WRONLY | os.O_APPEND)
            if app is not None:
                said_over['append'] = outcome(os.write, app, second)[1]
                said_over['fsync-append'] = outcome(os.fsync, app)[1]
                said_over['close-append'] = outcome(os.close, app)[1]
            said_over['fsync'] = outcome(os.fsync, fd)[1]
            said_over['close'] = outcome(os.close, fd)[1]
        got = (peer.path / name).read_bytes()
        print(f'{name}: after the reopen {({n: name_of(e) if e else "ok" for n, e in said_over.items()})}; peer st_size='
              f'{len(got)}; overwrite {"there" if got[:end] == patched else "gone" if got[at:at + 100] == base[at:at + 100] else "NEITHER"}; '
              f'pwrite bytes {got[end:end + PART] == first}; appended bytes {got[end + PART:] == second}', flush=True)
        check(f'{name}: after a reopen every accepted byte lands and nothing answers EIO',
              not any(said_over.values()) and got == patched + first + second)

    said = re.findall(r'^.*? give-back ino=.*$', owner.logp.read_text(errors='replace'), re.M)
    print(*said, sep='\n', flush=True)
    said = [line for line in said if f' ino={ovb_ino} ' not in line]
    _, err = outcome(os.fsync, fds['rejected'])
    print(f'rejected: fsync() with room={name_of(err)}', flush=True)
    check('pass ended after the rejections: the kept bytes are stored with no error',
          int(rejected[1]) > 0 and not err and look(peer.path / 'rejected') == (CHUNK + PART, tails['rejected'])
          and not outcome(os.close, fds.pop('rejected'))[1])
    check('one give-back line per dropped file, at the old end',
          len(said) == len(old) - 1 and
          all(sum(f'from={at} bytes={PART}' in line for line in said) == [v for n, v in old.items() if n != 'rejected'].count(at)
              for at in old.values()))
    failed = [what for what, passed in results.items() if not passed]
    print(f'RESULT {"PASS" if not failed else "FAIL " + "; ".join(failed)}', flush=True)
    return 1 if failed else 0


def main():
    if not k.fuse_ok() or not all((k.root / f'tests/faults/{f}').exists() for f in ('fullwait-client', 'efsd')):
        print('NOTRUN: needs /dev/fuse, fusermount3, efs-fuse, tests/faults/fullwait-client and tests/faults/efsd; not a pass')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k625-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_FAULT_PACK_MIN_AGE_MS'] = '600000'
    env['EFS_FAULT_GIVE_BACK_BUSY_FILE'] = str(work / 'give-back-busy')  # members: while it exists
    cluster = k.Cluster(work, 'cluster', [1, 2, 3], env)
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1, quota='4M' if node == 3 else '1G')
        cluster.wait_members([1, 2, 3], 3)
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        mount_env = dict(cluster.env, EFS_FAULT_FULL_WAIT_MS='1000',
                         EFS_FAULT_GIVE_BACK_HOLD_FILE=str(work / 'give-back-hold'),
                         EFS_FAULT_OPEN_SAMPLED_HOLD_FILE=str(work / 'open-sampled-hold'),
                         EFS_FAULT_GIVE_BACK_REJECTED_FILE=str(work / 'give-back-rejected'),
                         EFS_FAULT_FLUSH_STRIPE_HOLD_FILE=str(work / 'flush-stripe-hold'))
        owner = k.Mount(cluster, 1, 'owner', env=mount_env)
        peer = k.Mount(cluster, 2, 'peer', env=mount_env)
        fds = {}
        try:
            return cell(cluster, owner, peer, fds, work)
        finally:
            for fd in fds.values():  # a descriptor left open keeps the mount busy
                outcome(os.close, fd)
    finally:
        cluster.stop_all()
        print(f'run directory {work} (kept)', flush=True)


if __name__ == '__main__':
    raise SystemExit(main())
