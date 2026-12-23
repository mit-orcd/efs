#!/usr/bin/env python3
"""Run the legacy identity inventory and privileged Linux POSIX cases."""
import argparse
import errno
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import traceback

from posix_identity import A, B, C, CASES as IDENTITY, NotRun, acl, actor, denied, executable, ok, owned

NEW = []
NOW = (1 << 30) - 1
OMIT = NOW - 1
EXPLICIT = (946684800_000000000, 946684801_000000000)
PAYLOAD = b'identity fixture'
CASE_SECONDS = 15


class ExpectedFail(Exception):
    """A recorded difference from Linux, seen as recorded. Seeing Linux's answer instead is a FAIL."""


def on_efs(path):
    lines = [line.split() for line in Path('/proc/self/mounts').read_text().splitlines()]
    inside = [f for f in lines if os.path.commonpath([f[1], str(path)]) == f[1]]
    return max(inside, key=lambda f: len(f[1]))[2].startswith('fuse')


def differs(path, result, linux, efs):
    if not on_efs(path):
        assert result['errno'] == linux, result
        return
    assert result['errno'] == efs, ('the recorded difference from Linux is gone or changed', result)
    raise ExpectedFail(f'errno {efs} where Linux gives {linux}')


def case(fn):
    NEW.append(fn)
    return fn


def metadata(st):
    return dict(inode=st.st_ino, uid=st.st_uid, gid=st.st_gid,
                mode=stat.S_IMODE(st.st_mode), size=st.st_size, links=st.st_nlink,
                atime=st.st_atime_ns, mtime=st.st_mtime_ns, ctime=st.st_ctime_ns)


def snapshot(path, follow=True):
    result = metadata(path.stat(follow_symlinks=follow))
    print(str(path), result, flush=True)
    return result


def expect(st, **wanted):
    assert {k: st[k] for k in wanted} == wanted, (st, wanted)


@case
def chown_path_unchanged_ids(d, args):
    p = owned(d / 'file', A)
    for uid, gid, want_uid, want_gid in [(B, -1, B, A), (-1, C, B, C), (-1, -1, B, C)]:
        os.chown(p, uid, gid)
        expect(snapshot(p), uid=want_uid, gid=want_gid)
    assert p.read_bytes() == PAYLOAD


@case
def chown_at_and_symlink(d, args):
    p = owned(d / 'target', A)
    link = d / 'link'
    link.symlink_to(p.name)
    os.lchown(link, A, B)
    expect(snapshot(link, False), uid=A, gid=B)
    expect(snapshot(p), uid=A, gid=A)
    fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.chown(link.name, B, -1, dir_fd=fd, follow_symlinks=False)
        expect(snapshot(link, False), uid=B, gid=B)
        expect(snapshot(p), uid=A, gid=A)
        os.chown(link.name, -1, C, dir_fd=fd)
        expect(snapshot(link, False), uid=B, gid=B)
        expect(snapshot(p), uid=A, gid=C)
        os.chown(link, C, -1)
        expect(snapshot(link, False), uid=B, gid=B)
        expect(snapshot(p), uid=C, gid=C)
    finally:
        os.close(fd)


@case
def fchown_renamed_and_unlinked(d, args):
    p = owned(d / 'file', A)
    renamed = d / 'renamed'
    with p.open('rb') as stream:
        fd = stream.fileno()
        p.rename(renamed)
        os.fchown(fd, B, -1)
        expect(snapshot(renamed), uid=B, gid=A)
        p.write_bytes(b'replacement')
        renamed.unlink()
        os.fchown(fd, -1, C)
        st = metadata(os.fstat(fd))
        print('unlinked fd', st, flush=True)
        expect(st, uid=B, gid=C)
        assert stream.read() == PAYLOAD
        expect(snapshot(p), uid=0, gid=0)
        assert p.read_bytes() == b'replacement'


@case
def owner_chgrp_and_chown_denials(d, args):
    p = owned(d / 'file', A, 0o6755)
    for group in (B, C):
        ok(actor(A, 'chown', p, -1, group, gid=B, groups=(C,)))
        expect(snapshot(p), uid=A, gid=group, mode=0o755)
    before = snapshot(p)
    for uid, target_uid, target_gid, gid, groups in [
        (A, -1, A, B, (C,)), (A, B, -1, B, (C,)), (B, -1, B, B, (C,)),
    ]:
        denied(actor(uid, 'chown', p, target_uid, target_gid, gid=gid, groups=groups), errno.EPERM)
        assert snapshot(p) == before
    assert p.read_bytes() == PAYLOAD


@case
def chown_hardlink_ctime_and_setid(d, args):
    p = owned(d / 'file', A, 0o6755)
    alias = d / 'alias'
    os.link(p, alias)
    before = snapshot(alias)
    os.chown(p, B, -1)
    after = snapshot(alias)
    expect(after, uid=B, gid=A, mode=0o755, inode=before['inode'],
           mtime=before['mtime'], links=2, size=before['size'])
    assert after['ctime'] > before['ctime'], (before, after)
    assert snapshot(p) == after
    assert alias.read_bytes() == PAYLOAD


@case
def root_dac_mode_zero(d, args):
    p = owned(d / 'file', A, 0)
    sub = d / 'private'
    sub.mkdir()
    inner = owned(sub / 'inside', A, 0o666)
    os.chown(sub, A, A)
    sub.chmod(0)
    probe = owned(d / 'public', A, 0o666)
    ok(actor(B, 'read', probe))
    ok(actor(B, 'write', probe))
    for op, target in [('read', p), ('write', p), ('read', inner), ('write', inner)]:
        denied(actor(B, op, target), errno.EACCES)
    for target in (p, inner):
        assert ok(actor(0, 'read', target))['text'].encode() == PAYLOAD
        ok(actor(0, 'write', target))
        assert target.read_bytes() == PAYLOAD + b'changed'
    with p.open('rb') as stream:
        os.fchmod(stream.fileno(), 0o640)
    expect(snapshot(p), uid=A, gid=A, mode=0o640)
    p.chmod(0o604)
    expect(snapshot(p), uid=A, gid=A, mode=0o604)


@case
def root_sticky_rename_foreign(d, args):
    d.chmod(0o1777)
    src = owned(d / 'source', A)
    dst = owned(d / 'destination', B)
    before = snapshot(src)
    ok(actor(0, 'rename', src, dst))
    assert not src.exists()
    expect(snapshot(dst), inode=before['inode'], uid=A, gid=A)


@case
def root_exec_requires_execute_bit(d, args):
    p = executable(d, args.helper, uid=A, mode=0o644)
    denied(actor(0, 'exec', p), errno.EACCES)
    p.chmod(0o001)
    r = ok(actor(0, 'exec', p))
    assert r['exit'] == 0 and r['stdout'].split() == ['0'] * 4, r


@case
def root_explicit_timestamps(d, args):
    p = owned(d / 'file', A, 0o600)
    os.utime(p, ns=EXPLICIT)
    expect(snapshot(p), atime=EXPLICIT[0], mtime=EXPLICIT[1], uid=A, gid=A)
    with p.open('rb') as stream:
        times = tuple(t + 4_000_000_000 for t in EXPLICIT)
        os.utime(stream.fileno(), ns=times)
        expect(metadata(os.fstat(stream.fileno())), atime=times[0], mtime=times[1])
    expect(snapshot(p), atime=times[0], mtime=times[1])
    assert p.read_bytes() == PAYLOAD


def timestamp_file(d, mode=0o666):
    p = owned(d / 'file', A, mode)
    os.utime(p, ns=EXPLICIT)
    return p


def deny_timestamp(uid, operation, path, error, *times, **creds):
    before = snapshot(path)
    denied(actor(uid, operation, path, *times, **creds), error)
    assert snapshot(path) == before


def check_touch(uid, operation, path, *times, **creds):
    start = time.time_ns()
    ok(actor(uid, operation, path, *times, **creds))
    after = snapshot(path)
    end = time.time_ns()
    assert all(start // 10**9 <= after[key] // 10**9 <= end // 10**9
               for key in ('atime', 'mtime')), (start, after, end)


# K450 (D180): CAP_FOWNER passes chmod() and utimensat() on another user's file, as on Linux.
@case
def fowner_chmod_foreign(d, args):
    p = timestamp_file(d, 0o644)
    ok(actor(B, 'chmod', p, '600', caps=('fowner',)))
    expect(snapshot(p), uid=A, mode=0o600)


@case
def fowner_explicit_times_foreign(d, args):
    p = timestamp_file(d, 0o644)
    ok(actor(B, 'utime', p, *EXPLICIT, caps=('fowner',)))
    expect(snapshot(p), atime=EXPLICIT[0], mtime=EXPLICIT[1])
    ok(actor(B, 'utimensat', p, OMIT, NOW, caps=('fowner',)))


@case
def fowner_touch_unwritable(d, args):
    p = timestamp_file(d, 0o644)
    check_touch(B, 'utimensat_null', p, caps=('fowner',))


@case
def fowner_chmod_setgid(d, args):
    """CAP_FOWNER alone does not keep S_ISGID for a non-member; CAP_FSETID does."""
    p = timestamp_file(d, 0o644)
    os.chown(p, A, C)
    ok(actor(B, 'chmod', p, '2755', caps=('fowner',)))
    expect(snapshot(p), mode=0o755)
    ok(actor(B, 'chmod', p, '2755', caps=('fowner', 'fsetid')))
    expect(snapshot(p), mode=0o2755)


@case
def root_without_fowner_refused(d, args):
    p = owned(d / 'foreign', A, 0o644)
    denied(actor(0, 'chmod', p, '600', without=('fowner',)), errno.EPERM)
    deny_timestamp(0, 'utime', p, errno.EPERM, *EXPLICIT, without=('fowner',))
    assert stat.S_IMODE(p.stat().st_mode) == 0o644


@case
def root_without_dac_refused(d, args):
    p = owned(d / 'foreign', A, 0o600)
    denied(actor(0, 'read', p, without=('dac_override', 'dac_read_search')), errno.EACCES)
    ok(actor(0, 'read', p))


@case
def root_without_chown_refused(d, args):
    p = owned(d / 'foreign', A, 0o644)
    denied(actor(0, 'chown', p, str(B), str(B), without=('chown',)), errno.EPERM)
    assert p.stat().st_uid == A


@case
def userns_root_on_mapped_and_unmapped(d, args):
    """capable_wrt_inode_uidgid: a namespace's capability counts for inodes whose ids are mapped there."""
    d.chmod(0o755)
    mapped = owned(d / 'mapped', A, 0o600)
    unmapped = owned(d / 'unmapped', C, 0o600)
    ns = dict(ns_users=(B, A))
    ok(actor(0, 'read', mapped, **ns))
    ok(actor(0, 'chmod', mapped, '640', **ns))
    assert stat.S_IMODE(mapped.stat().st_mode) == 0o640
    denied(actor(0, 'read', unmapped, **ns), errno.EACCES)
    denied(actor(0, 'chmod', unmapped, '640', **ns), errno.EPERM)


@case
def userns_root_uid_mapped_gid_not(d, args):
    """inode_owner_or_capable asks for the uid only; capable_wrt_inode_uidgid for both ids."""
    d.chmod(0o755)
    p = d / 'halfmapped'
    owned(p, A, 0o600)
    os.chown(p, A, C)
    ns = dict(ns_users=(B, A))
    denied(actor(0, 'read', p, **ns), errno.EACCES)
    ok(actor(0, 'chmod', p, '600', **ns))


@case
def access_ignores_capability(d, args):
    """access() judges a non-root real uid by the mode bits; open() and chdir() by the capabilities too."""
    d.chmod(0o755)
    p = owned(d / 'foreign', A, 0o600)
    locked = d / 'locked'
    locked.mkdir()
    os.chown(locked, A, A)
    locked.chmod(0o700)
    cap = dict(caps=('dac_override',))
    for mask in (os.R_OK, os.W_OK):
        denied(actor(B, 'access', p, mask, **cap), errno.EACCES)
    ok(actor(B, 'read', p, **cap))
    ok(actor(B, 'chdir', locked, **cap))


@case
def access_in_set_uid_root_program(d, args):
    """What access() is for: a set-uid-root program asks whether its caller may read a root-owned file."""
    d.chmod(0o755)
    p = owned(d / 'rootfile', 0, 0o600)
    code = ('import ctypes,os,sys\n'
            'libc=ctypes.CDLL(None,use_errno=True)\n'
            'r=libc.access(os.fsencode(sys.argv[1]),os.R_OK)\n'
            'print(os.getuid(),os.geteuid(),ctypes.get_errno() if r else 0,len(open(sys.argv[1],"rb").read()))\n')
    # Beside the helper binary: outside the mount, on a local file system, and not /tmp (nosuid on many hosts).
    with tempfile.TemporaryDirectory(prefix='k450-suid-', dir=args.helper.parent) as local:
        assert not os.statvfs(local).f_flag & os.ST_NOSUID, f'{local} is mounted nosuid'
        os.chown(local, B, B)     # 0700 and B's: no other local user can run the set-uid program while it exists
        program = Path(local) / 'python'
        program.write_bytes(Path(sys.executable).resolve().read_bytes())
        program.chmod(0o4755)
        r = subprocess.run([str(program), '-I', '-c', code, str(p)], capture_output=True, text=True, timeout=8,
                           preexec_fn=lambda: (os.setgroups([]), os.setgid(B), os.setuid(B)))
        assert r.returncode == 0, r.stderr
        assert list(map(int, r.stdout.split())) == [B, 0, errno.EACCES, len(PAYLOAD)], r.stdout


@case
def access_search_by_capability_differs(d, args):
    """K450 remainder: the ACCESS request for X_OK alone on a directory is also what chdir() sends."""
    d.chmod(0o755)
    locked = d / 'locked'
    locked.mkdir()
    os.chown(locked, A, A)
    locked.chmod(0o700)
    for name in ('dac_override', 'dac_read_search'):
        result = actor(B, 'access', locked, os.X_OK, caps=(name,))
        assert result['errno'] == (0 if on_efs(d) else errno.EACCES), (name, result)
    differs(d, result, errno.EACCES, 0)


@case
def eaccess_by_capability_differs(d, args):
    """K450 remainder: the request does not say AT_EACCESS, so the capability is not asked."""
    d.chmod(0o755)
    p = owned(d / 'foreign', A, 0o600)
    differs(d, actor(B, 'eaccess', p, os.R_OK, caps=('dac_override',)), 0, errno.EACCES)


@case
def userns_capabilities_refused(d, args):
    """Full capabilities in an unprivileged user namespace grant nothing on another user's file."""
    p = timestamp_file(d, 0o644)
    before = snapshot(p)
    denied(actor(B, 'chmod', p, '600', userns=True), errno.EPERM)
    deny_timestamp(B, 'utime', p, errno.EPERM, *EXPLICIT, userns=True)
    assert snapshot(p) == before


@case
def userns_user_acts_only_on_own_files(d, args):
    """`unshare -U -r` by an unprivileged user: every capability inside, a map of one id (0 -> the user)."""
    d.chmod(0o755)
    other, own = owned(d / 'other', A, 0o600), owned(d / 'own', B, 0o600)
    sticky = d / 'sticky'
    sticky.mkdir()
    sticky.chmod(0o1777)
    theirs, mine = owned(sticky / 'theirs', A, 0o644), owned(sticky / 'mine', B, 0o644)
    ns = dict(userns=True)
    denied(actor(B, 'read', other, **ns))
    denied(actor(B, 'chmod', other, '644', **ns))
    denied(actor(B, 'chown', other, '0', '0', **ns))
    denied(actor(B, 'unlink', theirs, **ns))
    ok(actor(B, 'read', own, **ns))
    ok(actor(B, 'chmod', own, '640', **ns))
    ok(actor(B, 'chown', own, '0', '0', **ns))
    ok(actor(B, 'unlink', mine, **ns))
    assert (other.stat().st_uid, stat.S_IMODE(other.stat().st_mode), theirs.exists()) == (A, 0o600, True)


@case
def timestamp_nonowner_explicit_same(d, args):
    p = timestamp_file(d)
    deny_timestamp(B, 'utime', p, errno.EPERM, *EXPLICIT)


@case
def timestamp_nonowner_explicit_changed(d, args):
    p = timestamp_file(d)
    deny_timestamp(B, 'utime', p, errno.EPERM, *(t + 10**9 for t in EXPLICIT))


@case
def timestamp_nonowner_mixed_now_omit(d, args):
    p = timestamp_file(d)
    deny_timestamp(B, 'utimensat', p, errno.EPERM, NOW, OMIT)


@case
def timestamp_nonowner_both_omit(d, args):
    p = timestamp_file(d, 0o600)
    ok(actor(B, 'utimensat', p, OMIT, OMIT))
    expect(snapshot(p), atime=EXPLICIT[0], mtime=EXPLICIT[1])


@case
def timestamp_nonowner_both_now_writable(d, args):
    check_touch(B, 'utimensat', timestamp_file(d), NOW, NOW)


@case
def timestamp_nonowner_both_now_readonly(d, args):
    deny_timestamp(B, 'utimensat', timestamp_file(d, 0o644), errno.EACCES, NOW, NOW)


@case
def timestamp_nonowner_null_group_write(d, args):
    p = timestamp_file(d, 0o660)
    os.chown(p, A, C)
    deny_timestamp(B, 'utimensat_null', p, errno.EACCES)
    check_touch(B, 'utimensat_null', p, groups=(C,))


@case
def timestamp_root_mixed_now_omit(d, args):
    p = timestamp_file(d, 0o644)
    ok(actor(0, 'utimensat', p, NOW, OMIT))
    after = snapshot(p)
    assert after['atime'] > EXPLICIT[0], after
    expect(after, mtime=EXPLICIT[1])


@case
def timestamp_owner_readonly(d, args):
    p = timestamp_file(d, 0o400)
    times = tuple(t + 10**9 for t in EXPLICIT)
    ok(actor(A, 'utime', p, *times))
    expect(snapshot(p), atime=times[0], mtime=times[1])


@case
def timestamp_root_owned_directory(d, args):
    child = d / 'dir'
    child.mkdir(0o755)
    expect(snapshot(child), uid=0, mode=0o755)
    deny_timestamp(B, 'utimensat', child, errno.EACCES, NOW, NOW)
    child.chmod(0o777)
    check_touch(B, 'utimensat_null', child)


@case
def timestamp_export_root_readonly(d, args):
    root = args.mount
    admin = args.peer or root
    original = root.stat()
    try:
        admin.chmod(0o755)
        expect(snapshot(root), uid=0, mode=0o755)
        deny_timestamp(B, 'utimensat_null', root, errno.EACCES)
        deny_timestamp(B, 'futimens', root, errno.EACCES, NOW, NOW)
        deny_timestamp(B, 'utime', root, errno.EPERM, *EXPLICIT)
        deny_timestamp(B, 'futimens', root, errno.EPERM, NOW, OMIT)
        before = snapshot(root)
        ok(actor(B, 'futimens', root, OMIT, OMIT))
        expect(snapshot(root), atime=before['atime'], mtime=before['mtime'])
        ok(actor(0, 'futimens', root, NOW, OMIT))

        os.chown(admin, 0, C)
        admin.chmod(0o775)
        check_touch(B, 'futimens_null', root, groups=(C,))
        admin.chmod(0o757)
        deny_timestamp(B, 'futimens_null', root, errno.EACCES, groups=(C,))
    finally:
        os.chown(admin, original.st_uid, original.st_gid)
        admin.chmod(stat.S_IMODE(original.st_mode))


@case
def export_root_list_requires_read(d, args):
    """K455: opendir()/readdir() on the mount's top directory need read permission there."""
    root = args.mount
    admin = args.peer or root
    original = stat.S_IMODE(root.stat().st_mode)
    try:
        admin.chmod(0o755)
        ok(actor(B, 'listdir', root))
        for mode in (0o711, 0o700):
            admin.chmod(mode)
            denied(actor(B, 'listdir', root), errno.EACCES)
    finally:
        admin.chmod(original)


@case
def timestamp_export_root_writable(d, args):
    root = args.mount
    original = stat.S_IMODE(root.stat().st_mode)
    try:
        root.chmod(0o777)
        expect(snapshot(root), uid=0, mode=0o777)
        check_touch(B, 'utimensat', root, NOW, NOW)
        deny_timestamp(B, 'utime', root, errno.EPERM, *EXPLICIT)
    finally:
        root.chmod(original)


@case
def export_root_create_requires_write(d, args):
    """Apply ordinary search, mutation and sticky DAC at the export root."""
    root = args.mount
    admin = args.peer or root
    original = root.stat()
    prefix = d.parent.name + '-dac-'
    victim = owned(root / (prefix + 'victim'), B)
    foreign = owned(root / (prefix + 'foreign'), A)
    empty = root / (prefix + 'dir')
    empty.mkdir()
    d.chmod(0o777)
    local = owned(d / 'local', B)
    move = d / 'move'
    create = root / (prefix + 'new')
    mutations = (
        ('create', create, ()), ('mkdir', create, ()), ('symlink', create, (victim.name,)),
        ('link', victim, (create,)), ('unlink', victim, ()), ('rmdir', empty, ()),
        ('rename', victim, (move,)), ('rename', local, (create,)),
    )
    try:
        for mode in (0o755, 0o555):
            admin.chmod(mode)
            expect(snapshot(root), uid=0, mode=mode)
            for operation, path, params in mutations:
                denied(actor(B, operation, path, *params), errno.EACCES)
            assert not os.path.lexists(create) and not move.exists()
            assert empty.is_dir() and not list(empty.iterdir())
            assert victim.read_bytes() == local.read_bytes() == PAYLOAD
            expect(snapshot(victim), links=1)
        # Warm lookups on this mount before the peer changes search permission.
        ok(actor(B, 'read', victim))
        for mode in (0o700, 0o600):
            admin.chmod(mode)
            denied(actor(B, 'read', victim), errno.EACCES)
        admin.chmod(0o777)
        ok(actor(B, 'create', create))
        ok(actor(B, 'unlink', create))
        admin.chmod(0o1777)
        denied(actor(B, 'unlink', foreign), errno.EPERM, errno.EACCES)
        assert foreign.read_bytes() == PAYLOAD
        os.chown(admin, A, C)
        admin.chmod(0o770)
        denied(actor(B, 'create', create), errno.EACCES)
        ok(actor(B, 'create', create, groups=(C,)))
        ok(actor(B, 'unlink', create, groups=(C,)))
        admin.chmod(0o700)
        ok(actor(A, 'create', create))
        ok(actor(A, 'unlink', create))
    finally:
        os.chown(admin, original.st_uid, original.st_gid)
        admin.chmod(stat.S_IMODE(original.st_mode))
        for path in (victim, foreign, create, move):
            path.unlink(missing_ok=True)
        if empty.exists():
            empty.rmdir()


@case
def timestamp_dirty_write_sequence(d, args):
    p = timestamp_file(d)
    with open(p, 'r+b', buffering=0) as stream:
        assert os.pwrite(stream.fileno(), b'Z', 0) == 1
        # The earlier write can update mtime while the denied call runs.
        # A handler unit check covers whether denial reaches the flush path.
        denied(actor(B, 'utime', p, *EXPLICIT), errno.EPERM)
        ok(actor(A, 'utime', p, *EXPLICIT))
        os.fsync(stream.fileno())
    expect(snapshot(p), mtime=EXPLICIT[1])
    assert p.read_bytes() == b'Z' + PAYLOAD[1:]
    if args.peer:
        peer = args.peer / d.parent.name / d.name / p.name
        expect(snapshot(peer), mtime=EXPLICIT[1])
        assert peer.read_bytes() == b'Z' + PAYLOAD[1:]


@case
def timestamp_touch_group_write(d, args):
    # Both UTIME_NOW needs the owner or write permission; the group class decides for a member.
    p = owned(d / 'file', A, 0o664)
    os.chown(p, A, C)
    os.utime(p, ns=EXPLICIT)
    before = snapshot(p)
    denied(actor(B, 'utimensat', p, NOW, NOW), errno.EACCES)            # "other" has no write bit
    assert snapshot(p) == before
    ok(actor(B, 'utimensat', p, NOW, NOW, gid=C))                       # primary group may write
    assert snapshot(p)['mtime'] != before['mtime']
    ok(actor(B, 'utimensat', p, NOW, NOW, groups=(C,)))                 # supplementary group may write
    denied(actor(B, 'utime', p, *EXPLICIT, groups=(C,)), errno.EPERM)   # explicit times stay the owner's
    p.chmod(0o646)
    before = snapshot(p)
    denied(actor(B, 'utimensat', p, NOW, NOW, groups=(C,)), errno.EACCES)  # the group class wins over "other"
    assert snapshot(p) == before
    ok(actor(B, 'utimensat', p, NOW, NOW))                              # a non-member gets "other": writable


@case
def symlink_nofollow_timestamps(d, args):
    p = owned(d / 'target', A)
    link = d / 'link'
    link.symlink_to(p.name)
    before = snapshot(p)
    os.utime(link, ns=EXPLICIT, follow_symlinks=False)
    expect(snapshot(link, False), atime=EXPLICIT[0], mtime=EXPLICIT[1])
    assert snapshot(p) == before


@case
def authorized_fd_survives_chown_and_chmod(d, args):
    fd = os.open(d / 'file', os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    try:
        os.fchown(fd, A, A)
    finally:
        os.close(fd)
    # Open under A, then authorize the root controller to change metadata.
    child = """
import os, sys
p, uid = sys.argv[1], int(sys.argv[2])
assert os.getresuid() == os.getresgid() == (uid,)*3 and not os.getgroups()
print('credentials', os.getresuid(), os.getresgid(), os.getgroups(), flush=True)
fd = os.open(p, os.O_RDWR)
print('ready', flush=True)
assert sys.stdin.readline().strip() == 'changed'
assert os.pwrite(fd, b'held', 0) == 4 and os.pread(fd, 4, 0) == b'held'
os.fsync(fd)
os.close(fd)
"""
    p = d / 'file'
    with subprocess.Popen([sys.executable, '-c', child, str(p), str(A)],
                          user=A, group=A, extra_groups=[], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        print(proc.stdout.readline().strip(), flush=True)
        assert proc.stdout.readline().strip() == 'ready'
        os.chown(p, B, B)
        p.chmod(0)
        denied(actor(A, 'write', p), errno.EACCES)
        proc.communicate('changed\n', timeout=10)
        assert proc.returncode == 0, proc.returncode
    expect(snapshot(p), uid=B, gid=B, mode=0, size=4)
    assert p.read_bytes() == b'held'


def peer_descriptor(d, args, seed=b'a' * 4096):
    if not args.peer:
        raise NotRun('requires independent clients')
    primary = d / 'file'
    peer = args.peer / d.parent.name / d.name / primary.name
    primary.write_bytes(seed)
    return os.open(primary, os.O_RDONLY), peer


def peer_write(path, offset, data):
    writer = os.open(path, os.O_WRONLY)
    try:
        assert os.pwrite(writer, data, offset) == len(data)
        os.fsync(writer)
    finally:
        os.close(writer)


@case
def held_descriptor_peer_reads(d, args):
    fd, peer = peer_descriptor(d, args)
    try:
        assert os.pread(fd, 1, 4096) == b''  # warm the original EOF
        peer_write(peer, 8191, b'Z')
        assert os.pread(fd, 1, 8191) == b'Z', 'first read after peer growth'
        os.truncate(peer, 128)
        assert os.pread(fd, 2, 127) == b'a', 'short read after peer shrink'
        assert os.pread(fd, 1, 128) == b'', 'EOF after peer shrink'
        peer_write(peer, 0, b'Q')
        assert os.pread(fd, 1, 0) == b'Q', 'same-size peer write'
    finally:
        os.close(fd)


@case
def held_descriptor_peer_seeks(d, args):
    fd, peer = peer_descriptor(d, args)
    try:
        assert os.lseek(fd, 0, os.SEEK_HOLE) == 4096
        os.truncate(peer, 128)
        for how in (os.SEEK_HOLE, os.SEEK_DATA):
            position = os.lseek(fd, 0, os.SEEK_CUR)
            try:
                answer = os.lseek(fd, 128, how)
            except OSError as error:
                assert error.errno == errno.ENXIO, error
            else:
                raise AssertionError(f'peer shrink seek {how}: returned {answer}')
            assert os.lseek(fd, 0, os.SEEK_CUR) == position
        peer_write(peer, 8191, b'Z')
        assert os.lseek(fd, 8191, os.SEEK_DATA) == 8191
        assert os.lseek(fd, 8191, os.SEEK_HOLE) == 8192
    finally:
        os.close(fd)


@case
def persistence_prepare(d, args):
    if not args.peer:
        raise NotRun('requires independent EFS peer and remount')
    parent = d / 'sgid'
    parent.mkdir()
    os.chown(parent, A, C)
    parent.chmod(0o2775)
    child = parent / 'child'
    ok(actor(B, 'create', child, groups=(C,)))
    expect(snapshot(child), uid=B, gid=C)
    child.chmod(0o640)
    with child.open('r+b') as stream:
        os.fsync(stream.fileno())
    expect(snapshot(parent), uid=A, gid=C, mode=0o2775)
    expect(snapshot(child), uid=B, gid=C, mode=0o640, size=len(PAYLOAD))


def verify_persistence(d):
    expect(snapshot(d / 'sgid'), uid=A, gid=C, mode=0o2775)
    child = d / 'sgid' / 'child'
    expect(snapshot(child), uid=B, gid=C, mode=0o640, size=len(PAYLOAD))
    assert ok(actor(A, 'read', child, groups=(C,)))['text'].encode() == PAYLOAD
    denied(actor(A, 'write', child, groups=(C,)), errno.EACCES)
    denied(actor(C, 'read', child, gid=B), errno.EACCES)


@case
def independent_client_metadata(d, args):
    verify_persistence(args.peer / d.parent.name / 'persistence_prepare')


@case
def remounted_client_metadata(d, args):
    verify_persistence(args.mount / d.parent.name / 'persistence_prepare')


@case
def acl_named_group_and_chmod_mask(d, args):
    p = owned(d / 'file', A, 0o600)
    acl(p, f'u::rw-,g::---,g:{C}:rw-,m::rw-,o::---')
    ok(actor(B, 'read', p, groups=(C,)))
    ok(actor(B, 'write', p, groups=(C,)))
    denied(actor(B, 'read', p), errno.EACCES)
    p.chmod(0o640)
    ok(actor(B, 'read', p, groups=(C,)))
    denied(actor(B, 'write', p, groups=(C,)), errno.EACCES)


@case
def acl_default_named_group(d, args):
    parent = d / 'inherit'
    parent.mkdir()
    parent.chmod(0o777)
    acl(parent, f'u::rwx,g::---,g:{C}:rwx,m::rwx,o::---', default=True)
    p = parent / 'child'
    ok(actor(A, 'create', p))
    ok(actor(B, 'read', p, groups=(C,)))
    ok(actor(B, 'write', p, groups=(C,)))
    denied(actor(B, 'read', p), errno.EACCES)


def mount_record(path, control):
    fields = next(row.split() for row in Path('/proc/self/mountinfo').read_text().splitlines()
                  if row.split()[4] == str(path))
    split = fields.index('-')
    fstype = fields[split + 1]
    options = set(fields[5].split(',')) | set(fields[split + 3].split(','))
    assert {'nosuid', 'nodev'} <= options and 'noexec' not in options, fields
    if control:
        assert fstype in ('xfs', 'ext4'), fields
    else:
        assert fstype.startswith('fuse') and {'allow_other', 'user_id=0'} <= options, fields
        assert 'default_permissions' not in options, fields
    return fields


def preflight(base, args):
    assert os.getresuid() == os.getresgid() == (0, 0, 0)
    status = Path('/proc/self/status').read_text().splitlines()
    print('\n'.join(line for line in status if line.startswith(('Uid:', 'Gid:', 'Groups:', 'Cap'))))
    cap_eff = int(next(line.split()[1] for line in status if line.startswith('CapEff:')), 16)
    # CHOWN, DAC_OVERRIDE, FOWNER, FSETID, SETGID, SETUID.
    needed = sum(1 << bit for bit in (0, 1, 3, 4, 6, 7))
    assert cap_eff & needed == needed, hex(cap_eff)
    base.mkdir()
    base.chmod(0o777)
    for uid in (A, B, C):
        probe = base / f'access-{uid}'
        ok(actor(uid, 'create', probe))
        assert ok(actor(uid, 'read', probe))['text'].encode() == PAYLOAD
    if args.peer:
        other = args.peer / base.name
        for uid in (A, B, C):
            probe = other / f'peer-{uid}'
            ok(actor(uid, 'create', probe))
            assert ok(actor(uid, 'read', probe))['text'].encode() == PAYLOAD


def worker(name, args, base, result):
    os.environ['EFS_POSIX_ACTOR_TRACE'] = '1'
    try:
        if name == 'preflight':
            preflight(base, args)
        else:
            fn = next(fn for fn in IDENTITY + NEW if fn.__name__ == name)
            d = base / name
            d.mkdir()
            d.chmod(0o755)
            fn(d, args.helper if fn in IDENTITY else args)
        row = dict(result='PASS', detail='')
    except NotRun as exc:
        row = dict(result='SKIP', detail=str(exc))
    except ExpectedFail as exc:
        row = dict(result='XFAIL', detail=str(exc))
    except Exception as exc:
        traceback.print_exc()
        row = dict(result='FAIL', detail=f'{type(exc).__name__}: {exc}')
    atomic_json(result, row)


def atomic_json(path, payload):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload, indent=2) + '\n')
    tmp.replace(path)


def run_worker(name, args, log_dir):
    result = log_dir / f'{name}.json'
    assert not result.exists(), result
    cmd = [sys.executable, '-u', *sys.argv, '--worker', name, '--worker-result', str(result)]
    start = time.monotonic()
    with (log_dir / f'{name}.log').open('x') as log:
        print(json.dumps(cmd), file=log, flush=True)
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            proc.wait(timeout=CASE_SECONDS)
            if proc.returncode == 0 and result.exists():
                row = json.loads(result.read_text())
            else:
                row = dict(result='FAIL', detail=f'worker exit {proc.returncode} without result')
        except subprocess.TimeoutExpired:
            row = dict(result='FAIL', detail=f'case exceeded {CASE_SECONDS}s')
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                row = dict(result='FAIL', detail=f'worker {proc.pid} still blocked after SIGKILL')
    return dict(case=name, seconds=round(time.monotonic() - start, 6), **row)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mount', type=Path)
    p.add_argument('helper', type=Path)
    p.add_argument('--tag', required=True)
    p.add_argument('--evidence', type=Path, required=True)
    p.add_argument('--peer', type=Path)
    p.add_argument('--native-control', '--xfs-control', dest='xfs_control', action='store_true')
    p.add_argument('--after-remount', action='store_true')
    p.add_argument('--worker', help=argparse.SUPPRESS)
    p.add_argument('--worker-result', type=Path, help=argparse.SUPPRESS)
    args = p.parse_args()
    assert not sys.flags.optimize, 'assertions must be enabled'
    assert re.fullmatch(r'[A-Za-z0-9_-]+', args.tag), args.tag
    args.mount = args.mount.resolve()
    args.helper = args.helper.resolve(strict=True)
    if args.peer:
        args.peer = args.peer.resolve()
        assert args.peer != args.mount
    assert not (args.xfs_control and (args.peer or args.after_remount))
    base = args.mount / ('posix-root-' + args.tag)
    if args.worker:
        worker(args.worker, args, base, args.worker_result)
        return 0

    args.evidence.mkdir(exist_ok=True)
    names = [fn.__name__ for fn in IDENTITY + NEW]
    summary = args.evidence / 'results.json'
    logs = args.evidence / 'cases'
    mount = mount_record(args.mount, args.xfs_control)
    if args.after_remount:
        report = json.loads(summary.read_text())
        old_base = Path(report['fixture'])
        assert old_base.name == base.name and not report['complete']
        # Linux can immediately recycle mount IDs. The launcher stops the
        # original client and mounts the export at a new, owned path.
        assert args.mount != old_base.parent, 'requires a distinct remount path'
        assert not os.path.ismount(old_base.parent), 'original mount remains active'
        report['remountinfo'] = mount
    else:
        assert not summary.exists()
        mounts = [mount]
        if args.peer:
            mounts.append(mount_record(args.peer, False))
            assert mounts[0][0] != mounts[1][0] and mounts[0][2] != mounts[1][2], mounts
        logs.mkdir()
        report = dict(fixture=str(base), mountinfo=mounts, complete=False,
                      legacy=len(IDENTITY), additional=len(NEW),
                      rows=[dict(case=name, result='NOTRUN', detail='pending') for name in names])
        atomic_json(summary, report)
        report['preflight'] = run_worker('preflight', args, logs)
        atomic_json(summary, report)
    by_name = dict(zip(names, report['rows']))

    for i, name in enumerate(names):
        if (name == 'remounted_client_metadata') != args.after_remount:
            continue
        reason = None
        if report['preflight']['result'] != 'PASS':
            reason = 'positive credential/mount access preflight failed'
        if name in ('independent_client_metadata', 'remounted_client_metadata'):
            if by_name['persistence_prepare']['result'] != 'PASS':
                reason = 'persistence_prepare did not pass'
            elif name == 'remounted_client_metadata' and by_name['independent_client_metadata']['result'] != 'PASS':
                reason = 'independent_client_metadata did not pass'
        row = (dict(case=name, result='NOTRUN', detail=reason) if reason
               else run_worker(name, args, logs))
        by_name[name] = report['rows'][i] = row
        print(row['result'], name, row['detail'], flush=True)
        atomic_json(summary, report)

    if not args.after_remount and (args.xfs_control or not args.peer):
        by_name['remounted_client_metadata']['detail'] = 'requires independent EFS peer and remount'
    report['complete'] = all(row['detail'] != 'pending' for row in report['rows'])
    report['counts'] = {status: sum(row['result'] == status for row in report['rows'])
                        for status in ('PASS', 'FAIL', 'XFAIL', 'SKIP', 'NOTRUN')}
    atomic_json(summary, report)
    print(json.dumps(report['counts']), flush=True)
    return int(report['preflight']['result'] != 'PASS' or report['counts']['FAIL'] > 0)


if __name__ == '__main__':
    sys.exit(main())
