#!/usr/bin/env python3
"""K149: a rename reads the victim's inode row only after the ReadIndex of the victim's group.

host_ug_capture skips the RENAME guard for a victim with nlink > 1 and the destination
delta (xput) carries no EXCL, so a stale nrow with nlink > 1 turns the last link of a file
into nlink 0 with no DEL and no reap marker. The order is checked on the source of
server_raft_host_rename_at: the ReadIndex of the group of nsh precedes the nrow read. The
test also runs two mutants of the fix (ReadIndex removed, ReadIndex after the read) and
requires the check to refuse both. Fast: it reads the source only.
"""
import csrc

READ = 'efs_meta_apply_get_inode(h->kv, ndent.ino, &nrow)'
RI = ('if (rc == EFS_OK && xist && efs_raft_shard_group(nsh) != efs_raft_shard_group(psh) &&\n'
      '        efs_raft_shard_group(nsh) != efs_raft_shard_group(ish))\n'
      '        rc = host_read_index(h, efs_raft_shard_group(nsh), &hint);\n')


def body(s):
    a = s.index('void server_raft_host_rename_at(')
    return s[a:s.index('\n}\n', a)]


def check(s):
    b = body(s)
    r = b.index(READ)
    pre = b[:r]
    assert 'host_read_index(h, efs_raft_shard_group(nsh), &hint)' in pre, 'nrow is read before the victim group ReadIndex'
    assert pre.rindex('host_read_index(h, efs_raft_shard_group(nsh), &hint)') > pre.index('ish = (rc == EFS_OK)')


def main():
    s = csrc.module('raft_host')
    check(s)
    assert RI in s
    for name, m in (('removed', s.replace(RI, '', 1)),
                    ('after the read', s.replace(RI, '', 1).replace(READ + ';', READ + ';\n' + RI, 1))):
        try:
            check(m)
        except (AssertionError, ValueError):
            continue
        raise SystemExit('mutant not killed: ReadIndex ' + name)
    print('K149 rename victim order: ReadIndex of the victim group precedes the nrow read; 2 mutants killed PASS')


main()
