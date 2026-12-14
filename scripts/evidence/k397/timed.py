#!/usr/bin/env python3
"""K397 diagnostic only, never for merge. Usage: timed.py TREE

Timestamps (the mount log's) at fsync() entry and return and around each admission, by thread, so the time before the
first ADMIT of a failed fsync() can be read."""
import pathlib, sys

tree = pathlib.Path(sys.argv[1])

def patch(rel, old, new):
    p = tree / rel
    s = p.read_text()
    assert s.count(old) == 1, (rel, old)
    p.write_text(s.replace(old, new))

SAY = 'fprintf(stderr,"k397t tid=%lu {}\\n",(unsigned long)pthread_self(){});'
patch('src/client/efs_fuse/write.c',
      '    int rc = fuse_interrupt_end(fuse_fsync_run(ino, isdatasync, fi, "fsync"));\n',
      '    ' + SAY.format('fsync-begin ino=%llu', ',(unsigned long long)ino') + '\n'
      '    int rc = fuse_interrupt_end(fuse_fsync_run(ino, isdatasync, fi, "fsync"));\n'
      '    ' + SAY.format('fsync-end rc=%d', ',rc') + '\n')
HEAD = ('int efs_client_put_admit(efs_ino_t ino, uint32_t ci,\n'
        '                         const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],\n'
        '                         const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],\n'
        '                         uint32_t frag_len, uint32_t delta_off, uint32_t delta_len,\n'
        '                         struct efs_put_ticket *out)\n{\n')
ARGS = 'ino, ci, nodes, checksums, frag_len, delta_off, delta_len, out'
p = tree / 'src/client/put_ticket_owner.c'
s = p.read_text()
assert s.count(HEAD) == 1
i = s.index(HEAD)
j = s.index('\n}\n', i) + 3
wrapper = (HEAD + '    ' + SAY.format('admit-begin ino=%llu ci=%u', ',(unsigned long long)ino,ci') + '\n'
           f'    int k397rc = k397_admit({ARGS});\n'
           '    ' + SAY.format('admit-end ino=%llu ci=%u rc=%d', ',(unsigned long long)ino,ci,k397rc') + '\n    return k397rc;\n}\n')
s = s[:i] + HEAD.replace('int efs_client_put_admit(', 'static int k397_admit(') + s[i + len(HEAD):j] + wrapper + s[j:]
old = '    rc = efs_client_session_admit(ticket_shard(out), &out->id);\n    if (rc == EFS_OK) {\n        int batched'
assert s.count(old) == 1
s = s.replace(old, '    rc = efs_client_session_admit(ticket_shard(out), &out->id);\n    '
              + SAY.format('admit-session rc=%d', ',rc') + '\n    if (rc == EFS_OK) {\n        int batched')
p.write_text(s)
