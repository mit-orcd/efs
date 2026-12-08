#!/usr/bin/env python3
"""K263 merge gate: log each paired read view of a built tree. gate_probe.py TREE, then make; for a scratch copy only.
efs-fuse then prints `k263gate pair ok=.. map_rc=.. rc=.. ms=..` per pair (`slow pair` above 500 ms) and
`k263gate slow serial getattr` for a serial GETATTR above 500 ms."""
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
path.write_text(text)
