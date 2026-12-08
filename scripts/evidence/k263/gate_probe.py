#!/usr/bin/env python3
"""K263 merge gate: log each paired read view of a built tree. gate_probe.py TREE, then make; for a scratch copy only.
efs-fuse then prints `k263gate pair ok=.. map_rc=.. rc=.. ms=..` per pair (`slow pair` above 500 ms) and
`k263gate slow serial getattr` for a serial GETATTR above 500 ms, and `k263gate skip why=..` for a read that started no
pair (a read refused by the pair bound or without a connection prints neither)."""
import pathlib, sys

path = pathlib.Path(sys.argv[1]) / 'src/client/read.c'
text = path.read_text()


def sub(old, new):
    global text
    assert text.count(old) == 1, old
    text = text.replace(old, new)


sub('/* 1: *row and the mappings of [off, off + size) are one view',
    'static int64_t k263g_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); '
    'return t.tv_sec * 1000 + t.tv_nsec / 1000000; }\n\n/* 1: *row and the mappings of [off, off + size) are one view')
sub('        struct efs_conn *conn = efs_client_rpc_getattr_send(ino, &nid);\n',
    '        int64_t g0 = k263g_ms();\n        struct efs_conn *conn = efs_client_rpc_getattr_send(ino, &nid);\n')
sub('                 !efs_client_ino_has_unpublished_data(ino);\n        }\n',
    '                 !efs_client_ino_has_unpublished_data(ino);\n            int64_t g1 = k263g_ms() - g0;\n'
    '            fprintf(stderr, "k263gate %s ok=%d map_rc=%d rc=%d ms=%lld\\n", g1 > 500 ? "slow pair" : "pair", ok, '
    'map_rc, rc, (long long)g1);\n        }\n')
sub('    int rc = efs_client_data_view(ino, row);\n    if (rc == EFS_ERR_NOT_FOUND',
    '    int64_t g0 = k263g_ms();\n    int rc = efs_client_data_view(ino, row);\n    if (k263g_ms() - g0 > 500) '
    'fprintf(stderr, "k263gate slow serial getattr rc=%d ms=%lld\\n", rc, (long long)(k263g_ms() - g0));\n'
    '    if (rc == EFS_ERR_NOT_FOUND')
# why a read never started a pair
sub('    if (!size || k.ino != ino || off + size > k.size || k.opened != efs_client_map_open_stamp(ino) ||\n'
    '        ino == efs_client_strict_ino || efs_client_ino_has_unpublished_data(ino))\n        return 0;\n',
    '    const char *why = !size ? "empty" : ino == efs_client_strict_ino ? "shared-read" : k.ino != ino ? "no-entry" : '
    'k.opened != efs_client_map_open_stamp(ino) ? "opened-since" : off + size > k.size ? "past-known-size" : '
    'efs_client_ino_has_unpublished_data(ino) ? "unpublished" : NULL;\n'
    '    if (why) { fprintf(stderr, "k263gate skip why=%s\\n", why); return 0; }\n')
sub('    if (ci0 / EFS_CHUNK_GROUP_SIZE != (ci1 - 1) / EFS_CHUNK_GROUP_SIZE)\n        return 0;\n',
    '    if (ci0 / EFS_CHUNK_GROUP_SIZE != (ci1 - 1) / EFS_CHUNK_GROUP_SIZE) { fprintf(stderr, "k263gate skip why=two-groups\\n"); return 0; }\n')
path.write_text(text)
