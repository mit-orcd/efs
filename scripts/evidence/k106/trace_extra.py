#!/usr/bin/env python3
"""K106 (Nov 27): trace lines on a COPY of the source tree, never committed as a build.
Runs scripts/evidence/task-gg/trace_patch.py (still applies on ced200c52), then adds what names the holder of a window or of
the publication slot: PUT window open/close, fragment send and reply per node, the two slot owners and the inodes of every
REPORT put on the wire.   Usage: trace_extra.py <tree>"""
import subprocess, sys
from pathlib import Path

root = Path(sys.argv[1])
subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / 'task-gg/trace_patch.py'), str(root)], check=True)


def edit(rel, a, b):
    p = root / rel
    s = p.read_text()
    assert s.count(a) == 1, (rel, a, s.count(a))
    p.write_text(s.replace(a, b))


W = 'src/client/write.c'
PW = 'src/client/put_window.c'
edit(PW, 'void put_win_open(efs_ino_t ino)\n{\n    int free_i = -1, i;\n',
     'void put_win_open(efs_ino_t ino)\n{\n    int free_i = -1, i;\n    TR("win-open win=%llu", (unsigned long long)ino);\n')
edit(PW, 'void put_win_close(efs_ino_t ino)\n{\n    int i, found = 0;\n',
     'void put_win_close(efs_ino_t ino)\n{\n    int i, found = 0;\n    TR("win-close win=%llu", (unsigned long long)ino);\n')
edit(W, 'static int put_recv_reply(efs_node_id_t nid, struct efs_conn *conn,',
     'static int put_recv_reply_inner(efs_node_id_t, struct efs_conn *, efs_ino_t, uint32_t, uint8_t, uint64_t *, uint64_t *, uint64_t *);\n'
     'static int put_recv_reply(efs_node_id_t nid, struct efs_conn *conn, efs_ino_t ino, uint32_t ci, uint8_t fi,\n'
     '                          uint64_t *seq_out, uint64_t *epoch_out, uint64_t *ack_out)\n{\n'
     '    int r = put_recv_reply_inner(nid, conn, ino, ci, fi, seq_out, epoch_out, ack_out);\n'
     '    TR("frag-reply chunk=%u node=%u r=%d", ci, (unsigned)nid, r);\n    return r;\n}\n'
     'static int put_recv_reply_inner(efs_node_id_t nid, struct efs_conn *conn,')
edit(W, '        pending[i] = 1;\n    }\n',
     '        pending[i] = 1;\n        TR("frag-send chunk=%u node=%u", chunk_index, (unsigned)nodes[i]);\n    }\n')
edit(W, '            (pub = pub_take_locked(only_ino, NULL, 0)) >= 0)\n            break;',
     '            (pub = pub_take_locked(only_ino, NULL, 0)) >= 0) {\n            TR("pub-take slot=%d only=%llu sync=%d", pub, (unsigned long long)only_ino, sync);\n            break;\n        }')
edit('src/client/inode_rpc.c', '    int recv_ms = EFS_IO_TIMEOUT_MS + (int)(count / 2u);\n',
     '    int recv_ms = EFS_IO_TIMEOUT_MS + (int)(count / 2u);\n'
     '    for (i = 0; i < ino_count; i++)\n'
     '        TR("report-wire sync=%d records=%u ino_of=%llu", sync, count, (unsigned long long)irecs[i].ino);\n')
print('extra patched', root)
