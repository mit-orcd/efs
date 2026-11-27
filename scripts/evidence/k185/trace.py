#!/usr/bin/env python3
"""trace.py TREE: K185 client trace, for a host copy of the source only (never committed into src/).

Lines on the mount's stderr when it runs with EFS_K185=1, each with a wall-clock time in seconds and the thread:
  K185 A   an RPC row is adopted: its size and content epoch, and the size the local row had
  K185 E   a content epoch is noted for an inode (getattr, lookup or GETCHUNKS reply), with the caller
  K185 R   a read request: the size the local row gave it
  K185 Z   a zero-copy reply, with the size used
  K185 C   a chunk of a read after the mapping step: whether the mapping was fresh and whether a row exists
  K185 H   a chunk read as a hole (zero filled)
  K185 D   a local mapping dropped because GETCHUNKS did not return it
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])
HDR = '''
static void k185(const char *fmt, ...)
{
    static int on = -1;
    if (on < 0) on = getenv("EFS_K185") != NULL;
    if (!on) return;
    char line[256]; struct timespec ts; va_list ap;
    clock_gettime(CLOCK_REALTIME, &ts);
    va_start(ap, fmt); vsnprintf(line, sizeof(line), fmt, ap); va_end(ap);
    fprintf(stderr, "K185 %lld.%06ld t%lx %s\\n", (long long)ts.tv_sec, ts.tv_nsec / 1000,
            (unsigned long)pthread_self(), line);
}
'''
U = '(unsigned long long)'


def patch(rel, anchor_after_includes, edits):
    p = tree / rel
    s = p.read_text()
    for old, new in [(anchor_after_includes, '#include <stdarg.h>\n#include <time.h>\n' + HDR + '\n' + anchor_after_includes)] + edits:
        assert s.count(old) == 1, (rel, old, s.count(old))
        s = s.replace(old, new)
    p.write_text(s)


patch('src/client/ops.c', 'static void adopt_rpc_inode(const struct efs_inode *rpc)\n{', [
    ('        int shrink = rpc->size < local.size && !local_dirty;\n',
     '        int shrink = rpc->size < local.size && !local_dirty;\n'
     f'        k185("A ino=%llu rpc_size=%llu rpc_epoch=%llu local_size=%llu dirty=%d", {U}rpc->ino, {U}rpc->size, '
     f'{U}rpc->content_epoch, {U}local.size, local_dirty);\n'),
])
s = (tree / 'src/client/ops.c').read_text()
# the helper must precede its first use, which is above adopt_rpc_inode
s = s.replace('#include <stdarg.h>\n#include <time.h>\n' + HDR + '\n', '', 1)
for old, new in [
    ('void efs_client_epoch_note(efs_ino_t ino, uint64_t epoch)\n{',
     '#include <stdarg.h>\n' + HDR + '\nvoid efs_client_epoch_note(efs_ino_t ino, uint64_t epoch)\n{\n'
     f'    k185("E ino=%llu epoch=%llu caller=%p", {U}ino, {U}epoch, __builtin_return_address(0));'),
    ('            dropped = efs_export_drop_chunk(&g_client.export, ino, ci);\n',
     '            dropped = efs_export_drop_chunk(&g_client.export, ino, ci);\n'
     f'        if (dropped) k185("D ino=%llu ci=%u", {U}ino, ci);\n'),
]:
    assert s.count(old) == 1, old
    s = s.replace(old, new)
(tree / 'src/client/ops.c').write_text(s)

patch('src/client/read.c', 'static int client_read_run(', [
    ('    uint64_t file_size = inode.size;\n\n    if (offset >= file_size) {',
     '    uint64_t file_size = inode.size;\n'
     f'    k185("R ino=%llu off=%llu size=%zu row_size=%llu", {U}ino, {U}offset, size, {U}file_size);\n\n'
     '    if (offset >= file_size) {'),
    ('        get_pool_run(jobs, batch);\n',
     '        for (uint32_t i = 0; i < batch; i++) {\n'
     '            pthread_mutex_lock(&g_client.idx_mu);\n'
     '            struct efs_chunk_entry k;\n'
     '            int row = efs_export_get_chunk(&g_client.export, ino, jobs[i].ci, &k) == EFS_OK;\n'
     '            pthread_mutex_unlock(&g_client.idx_mu);\n'
     f'            k185("C ino=%llu ci=%u fresh=%d row=%d visible=%d view_epoch=%llu", {U}ino, jobs[i].ci, fresh, row, '
     f'row && k.read_view.count ? (int)k.read_view.parts[0].len : -1, row ? {U}k.read_view.fence_epoch : 0ull);\n'
     '        }\n'
     '        get_pool_run(jobs, batch);\n'),
])
s = (tree / 'src/client/read.c').read_text()
s = s.replace('#include <stdarg.h>\n#include <time.h>\n' + HDR + '\n', '', 1)
first = 'static void get_two_parallel(struct frag_get_job *jobs);\n'
for old, new in [
    (first, '#include <stdarg.h>\n#include <time.h>\n' + HDR + '\n' + first),
    ('        memset(job->chunk, 0, chunk_size);\n        efs_dcache_overlay(job->ino, job->ci, job->chunk, chunk_size);\n',
     f'        k185("H ino=%llu ci=%u", {U}job->ino, job->ci);\n'
     '        memset(job->chunk, 0, chunk_size);\n        efs_dcache_overlay(job->ino, job->ci, job->chunk, chunk_size);\n'),
    ('    efs_client_stage_touch(ino);\n    if (t_seq_ino == ino && offset == t_seq_next)\n        t_seq_run++;\n'
     '    else\n        t_seq_run = 1;\n    t_seq_ino = ino;\n    t_seq_next = offset + size;\n    maybe_prefetch(',
     f'    k185("Z ino=%llu off=%llu size=%zu row_size=%llu", {U}ino, {U}offset, size, {U}inode.size);\n'
     '    efs_client_stage_touch(ino);\n    if (t_seq_ino == ino && offset == t_seq_next)\n        t_seq_run++;\n'
     '    else\n        t_seq_run = 1;\n    t_seq_ino = ino;\n    t_seq_next = offset + size;\n    maybe_prefetch('),
]:
    assert s.count(old) == 1, old
    s = s.replace(old, new)
(tree / 'src/client/read.c').write_text(s)
print('K185 trace applied')
