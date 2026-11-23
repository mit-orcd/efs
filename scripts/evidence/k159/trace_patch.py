#!/usr/bin/env python3
"""Patch a COPY of a tree for the K159 pin traces: K159P log lines in src/client/efs_fuse/lookup.c (open_done, pin_put,
armed-lookup, release) and `-d` on mount B in tests/k33_daemons.py. With `wait-free` also the ESTALE-prone server:
step 1's lookup re-read and lease-intent waits are switched off, so ESTALE is common enough to arm pids in seconds.
Usage: python3 scripts/evidence/k159/trace_patch.py <tree-copy> [wait-free]. Never run it on a tree that is built for a gate."""
import sys
root = sys.argv[1]


def sub(path, a, b):
    s = open(path).read()
    assert a in s, (path, a)
    open(path, 'w').write(s.replace(a, b, 1))


L = root + '/src/client/efs_fuse/lookup.c'
sub(L, '    pid_t pid = fuse_req_ctx(req)->pid;\n    struct k159_gone g[K159_PINS + K159_PINS]; unsigned n = 0;',
    '    pid_t pid = fuse_req_ctx(req)->pid;\n    fprintf(stderr, "K159P open_done pid=%d rc=%d\\n", (int)pid, rc);\n    struct k159_gone g[K159_PINS + K159_PINS]; unsigned n = 0;')
sub(L, '    uint64_t now = fuse_now_us();\n    pthread_mutex_lock(&k159_mu);\n    n = k159_expire_locked(now, g);\n    unsigned i = 0, oldest = 0, mine = K159_PINS;',
    '    uint64_t now = fuse_now_us();\n    fprintf(stderr, "K159P pin_put pid=%d ino=%llu\\n", (int)pid, (unsigned long long)ino);\n    pthread_mutex_lock(&k159_mu);\n    n = k159_expire_locked(now, g);\n    unsigned i = 0, oldest = 0, mine = K159_PINS;')
sub(L, '            int orc = efs_fuse_open_ino((fuse_ino_t)row.ino, &pfi);\n',
    '            int orc = efs_fuse_open_ino((fuse_ino_t)row.ino, &pfi);\n            fprintf(stderr, "K159P armed-lookup pid=%d name=%s ino=%llu try=%d open=%d\\n", (int)pid, name, (unsigned long long)row.ino, t, orc);\n')
sub(L, '    for (unsigned i = 0; i < n; i++) (void)efs_fuse_release_ino(g[i].ino, &g[i].fi);',
    '    for (unsigned i = 0; i < n; i++) { fprintf(stderr, "K159P release ino=%llu\\n", (unsigned long long)g[i].ino); (void)efs_fuse_release_ino(g[i].ino, &g[i].fi); }')
sub(root + '/tests/k33_daemons.py', "[str(FUSE), c.ep(node), str(self.path), '-f']",
    "[str(FUSE), c.ep(node), str(self.path), '-f'] + (['-d'] if name == 'mntB' else [])")
if len(sys.argv) > 2 and sys.argv[2] == 'wait-free':
    R = root + '/src/server/raft_host.c'
    sub(R, 'if (!t_lookup_replaced || reply->rpc.status != EFS_INODE_RPC_BUSY || now_us_() >= end)',
        'if (1 || !t_lookup_replaced || reply->rpc.status != EFS_INODE_RPC_BUSY || now_us_() >= end)')
    sub(R, 'host_lease_intent_wait(h, group, cmd, clen, &hint) == EFS_OK)',
        '0 && host_lease_intent_wait(h, group, cmd, clen, &hint) == EFS_OK)')
