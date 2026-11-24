#!/usr/bin/env python3
"""K165: a rename answered STALE returns to efs_client_rename_at at once; the RPC layer does not sleep 50 ms on the
writer ladder and resend the identical request (src/client/inode_rpc.c, both STALE branches). Source-text check with
a mutant: the pause put back (the `!stale_to_caller(type)` guard removed) must be refused by the same assertions.
The other types in stale_retryable keep their STALE retry (K164: rmdir relies on INODE_UNLINK re-running on STALE)."""
import pathlib, re, sys

SRC = (pathlib.Path(__file__).resolve().parents[1] / 'src/client/inode_rpc.c').read_text()


def check(s):
    f = s[s.index('static int stale_to_caller('):]
    f = f[:f.index('\n}\n')]
    assert re.findall(r'EFS_MSG_\w+', f) == ['EFS_MSG_INODE_RENAME_AT'], 'only RENAME_AT goes straight back to the caller'
    r = s[s.index('static int stale_retryable('):]
    r = r[:r.index('\n}\n')]
    for t in ('INODE_CREATE', 'INODE_UNLINK', 'INODE_LINK', 'INODE_RENAME_AT'):
        assert 'EFS_MSG_' + t in r, t
    branches = re.findall(r'if \(r->status == EFS_INODE_RPC_STALE && stale_retryable\(type\) && (.*)\) \{', s)
    assert len(branches) == 2, branches
    for b in branches:
        # N4: a STALE that names a participant leader keeps the redirect (primary_id), so only a plain one goes back
        assert b == '!(stale_to_caller(type) && !r->primary_id)', b


check(SRC)
for old, new, what in ((' && !(stale_to_caller(type) && !r->primary_id)) {', ') {', 'the pause put back'),
                       (' && !r->primary_id)) {', ')) {', 'the participant-leader redirect dropped')):
    mut = SRC.replace(old, new)
    assert mut != SRC
    try:
        check(mut)
    except AssertionError:
        pass
    else:
        sys.exit('mutant survived: %s is not refused' % what)
print('k165 rename STALE: no RPC-layer pause for INODE_RENAME_AT, other types keep their retry; two mutants killed PASS')
