#!/usr/bin/env python3
"""K470, private, never for landing: a member answers BUSY to the open lease's request while the file named by
K470_BUSY exists. Apply in a scratch tree: python3 scripts/evidence/k470/busy_patch.py (from the tree root)."""
p = 'src/server/raft_host.c'
s = open(p).read()
a = '    cmd = payload + 1;\n    clen = plen - 1;\n'
assert s.count(a) == 1
open(p, 'w').write(s.replace(a, a + '''    const char *busy = getenv("K470_BUSY");
    if (busy && clen >= 58 && cmd[0] == EFS_MD_CMD_SESSION &&
        (cmd[1] == EFS_MD_SESS_LEASE_EDGE_DEFERRED || cmd[1] == EFS_MD_SESS_LEASE_PROBE_DEFERRED) &&
        (cmd[57] & EFS_LEASE_EDGE_OPEN) && !access(busy, F_OK)) {
        out->rc = EFS_ERR_BUSY;
        return;
    }
'''))
