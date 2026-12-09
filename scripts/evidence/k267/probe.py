#!/usr/bin/env python3
"""K267: add per-fragment GET counters to a SCRATCH copy of the tree. usage: probe.py TREE

Each efsd mmaps $K267_DIR/k267.<pid>: per phase calls, thread-CPU ns and wall ns, then open misses and voluntary
context switches of the serving threads. `empty` is one timed nothing per GET: the probe's own cost per phase.
Never apply to a tree you commit."""
import sys
from pathlib import Path

tree = Path(sys.argv[1])
HEAD = r'''
#include <stdint.h>
#include <time.h>
#include <sys/resource.h>
enum { K_OPEN, K_ALLOC, K_PREAD, K_COPY1, K_COPY2, K_CLOSE, K_VERIFY, K_STORE, K_SEND, K_GET, K_EMPTY, K_N };
struct k267 { uint64_t n[K_N], cpu[K_N], wall[K_N], open_miss, nvcsw; };
extern struct k267 *k267;
struct k267_t { uint64_t c, w; };
static inline uint64_t k267_ns(clockid_t id)
{ struct timespec t; clock_gettime(id, &t); return (uint64_t)t.tv_sec * 1000000000u + t.tv_nsec; }
static inline struct k267_t k267_start(void)
{ struct k267_t t = { k267_ns(CLOCK_THREAD_CPUTIME_ID), k267_ns(CLOCK_MONOTONIC) }; return t; }
static inline void k267_add(int p, struct k267_t t)
{
    __atomic_add_fetch(&k267->cpu[p], k267_ns(CLOCK_THREAD_CPUTIME_ID) - t.c, __ATOMIC_RELAXED);
    __atomic_add_fetch(&k267->wall[p], k267_ns(CLOCK_MONOTONIC) - t.w, __ATOMIC_RELAXED);
    __atomic_add_fetch(&k267->n[p], 1, __ATOMIC_RELAXED);
}
#define K267(p, stmt) do { struct k267_t k_ = k267_start(); stmt; k267_add(p, k_); } while (0)
'''
MAP = r'''
#include "k267.h"
#include <sys/mman.h>
static struct k267 k267_none;
struct k267 *k267 = &k267_none;
__attribute__((constructor)) static void k267_map(void)
{
    const char *d = getenv("K267_DIR");
    char p[4096];
    if (!d) return;
    snprintf(p, sizeof(p), "%s/k267.%ld", d, (long)getpid());
    int fd = open(p, O_RDWR | O_CREAT, 0600);
    if (fd < 0 || ftruncate(fd, sizeof(struct k267))) abort();
    void *m = mmap(NULL, sizeof(struct k267), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (m == MAP_FAILED) abort();
    k267 = m;
    close(fd);
}
'''


def sub(path, old, new):
    text = path.read_text()
    assert text.count(old) == 1, (path.name, old, text.count(old))
    path.write_text(text.replace(old, new))


(tree / 'src/server/k267.h').write_text('#pragma once\n' + HEAD)
store = tree / 'src/server/store.c'
sub(store, '#include "efs/telemetry.h"\n', '#include "efs/telemetry.h"\n' + MAP)
# server_frag_pread: its own bounce buffer and copy
aligned = 'if (bounce != out) {' in store.read_text()  # the tree that reads into an aligned caller buffer
if aligned:
    sub(store, 'else if (posix_memalign((void **)&bounce, 4096, alloc) != 0) { errno = ENOMEM; return -1; }\n',
        'else { int k_rc; K267(K_ALLOC, k_rc = posix_memalign((void **)&bounce, 4096, alloc));\n'
        '        if (k_rc != 0) { errno = ENOMEM; return -1; } }\n')
else:
    sub(store, '    if (posix_memalign((void **)&bounce, 4096, alloc) != 0) { errno = ENOMEM; return -1; }\n',
        '    int k_rc;\n    K267(K_ALLOC, k_rc = posix_memalign((void **)&bounce, 4096, alloc));\n'
        '    if (k_rc != 0) { errno = ENOMEM; return -1; }\n')
sub(store, '        ssize_t n = pread(fd, bounce + done, alloc - done, off + (off_t)done);\n',
    '        ssize_t n;\n        K267(K_PREAD, n = pread(fd, bounce + done, alloc - done, off + (off_t)done));\n')
sub(store, 'memcpy(out, bounce, copy);', 'K267(K_COPY1, memcpy(out, bounce, copy));')
# read_file_bytes
sub(store, '    int fd = server_frag_open(path, O_RDONLY, 0);\n    if (fd < 0)\n        return errno == ENOENT',
    '    int fd;\n    K267(K_OPEN, fd = server_frag_open(path, O_RDONLY, 0));\n'
    '    if (fd < 0) __atomic_add_fetch(&k267->open_miss, 1, __ATOMIC_RELAXED);\n'
    '    if (fd < 0)\n        return errno == ENOENT')
sub(store, '    memcpy(buf, aligned, *got);\n', '    K267(K_COPY2, memcpy(buf, aligned, *got));\n')
sub(store, '    free(aligned);\n    close(fd);\n    if (n < 0)',
    '    free(aligned);\n    K267(K_CLOSE, close(fd));\n    if (n < 0)')
sub(store, '        rc = efs_frag_verify(data, *data_len, rec, rec_ok ? sizeof(rec) : 0,\n'
    '                             &want, checksum, &field);\n',
    '        K267(K_VERIFY, rc = efs_frag_verify(data, *data_len, rec, rec_ok ? sizeof(rec) : 0,\n'
    '                             &want, checksum, &field));\n')
h = tree / 'src/server/handler.c'
sub(h, '        case EFS_MSG_GET_CHUNK: {\n', '        case EFS_MSG_GET_CHUNK: {\n            struct k267_t k_get = k267_start();\n')
sub(h, '                    rc = efs_store_get(&st, &fid, dptr, &data_len,\n                                       reply + 1, &sum_ok);\n',
    '                    K267(K_STORE, rc = efs_store_get(&st, &fid, dptr, &data_len,\n'
    '                                       reply + 1, &sum_ok));\n')
sub(h, '                else\n                    efs_conn_send_msg(conn, EFS_MSG_GET_CHUNK_REPLY, reply,\n                                      out_len);\n',
    '                else\n                    K267(K_SEND, efs_conn_send_msg(conn, EFS_MSG_GET_CHUNK_REPLY, reply,\n'
    '                                      out_len));\n')
sub(h, '                server_export_put(g_server, ex);\n            }\n            break;\n        }\n        case EFS_MSG_PUT_CHUNK: {',
    '                server_export_put(g_server, ex);\n            }\n'
    '            k267_add(K_GET, k_get);\n            K267(K_EMPTY, );\n'
    '            { static __thread long last = -1; struct rusage ru; getrusage(RUSAGE_THREAD, &ru);\n'
    '              if (last >= 0) __atomic_add_fetch(&k267->nvcsw, ru.ru_nvcsw - last, __ATOMIC_RELAXED);\n'
    '              last = ru.ru_nvcsw; }\n'
    '            break;\n        }\n        case EFS_MSG_PUT_CHUNK: {')
sub(h, '#include "server_internal.h"\n', '#include "server_internal.h"\n#include "k267.h"\n')
print('probed', tree)
