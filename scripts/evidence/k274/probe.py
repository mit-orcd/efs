#!/usr/bin/env python3
"""K274 probe: usage: probe.py TREE. Patches a scratch copy (never committed): efs-fuse prints one line per write
request, per part-chunk piece of it, and per read of an old chunk (site=load inside write(), site=snap at flush,
site=replay/spanrep after STALE), with the chunk index and the time in microseconds."""
import re, sys
from pathlib import Path

t = Path(sys.argv[1])


def edit(path, pairs):
    p = t / path
    s = p.read_text()
    for old, new in pairs:
        assert s.count(old) == 1, old
        s = s.replace(old, new)
    p.write_text(s)


NS = ('static uint64_t k274_ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);'
      'return (uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec;}\n')


def timed(call, site):
    return ('{ uint64_t k274_a = k274_ns(); %s;\n  fprintf(stderr, "k274 get site=%s ino=%%llu ci=%%u us=%%llu\\n", '
            '(unsigned long long)ino, ci, (unsigned long long)((k274_ns() - k274_a) / 1000)); }' % (call, site))


edit('src/client/write.c', [
    ('#define BASE_STEP(rc, call)', NS + '#define BASE_STEP(rc, call)'),
    ('BASE_STEP(frc, efs_client_fetch_published_chunk(ino, ci, chunk, cs));',
     timed('BASE_STEP(frc, efs_client_fetch_published_chunk(ino, ci, chunk, cs))', 'load')),
    ('    int rc = efs_client_pull_chunks_range_absent(ino, ci, ci + 1, &absent);\n    if (rc != EFS_OK)',
     '    uint64_t k274_r = k274_ns();\n'
     '    int rc = efs_client_pull_chunks_range_absent(ino, ci, ci + 1, &absent);\n'
     '    fprintf(stderr, "k274 row ino=%llu ci=%u absent=%d us=%llu\\n", (unsigned long long)ino, ci, absent & 1, '
     '(unsigned long long)((k274_ns() - k274_r) / 1000));\n    if (rc != EFS_OK)'),
    ('    BASE_STEP(rc, efs_client_fetch_published_chunk_obs(ino, ci, base, len, obs,\n'
     '                                                       have_obs));',
     timed('BASE_STEP(rc, efs_client_fetch_published_chunk_obs(ino, ci, base, len, obs, have_obs))', 'snap')),
    ('        BASE_STEP(rc, efs_client_fetch_published_chunk_obs(ino, ci, img, len, &obs,\n'
     '                                                           &have_obs));',
     timed('BASE_STEP(rc, efs_client_fetch_published_chunk_obs(ino, ci, img, len, &obs, &have_obs))', 'spanrep')),
    ('        BASE_STEP(rc, efs_client_fetch_published_chunk_obs(ino, ci, base, len, &fobs,\n'
     '                                                           &have_fobs));',
     timed('BASE_STEP(rc, efs_client_fetch_published_chunk_obs(ino, ci, base, len, &fobs, &have_fobs))', 'replay')),
])
# of the flush-time reads: how many are for a chunk whose own ranges cover it entirely
def cover(line):
    return ('        if (nrange == 1 && !roff[0] && rlen[0] == len)\n            fprintf(stderr, "k274 cover ino=%llu ci=%u\\n", '
            '(unsigned long long)ino, ci);\n' + line)


edit('src/client/write.c', [(l, cover(l)) for l in (
    '        int fetch_rc = dcache_fetch_merge_base(ino, ci, base, len, &obs,\n',
    '            int rrc = dcache_fetch_merge_base(ino, ci, base, len,\n')])
edit('src/client/efs_fuse/write.c', [
    ('    if (!cs)\n        return -EIO;\n    while (left && !failed) {',
     '    if (!cs)\n        return -EIO;\n'
     '    fprintf(stderr, "k274 req ino=%llu off=%llu len=%zu\\n", (unsigned long long)ino, '
     '(unsigned long long)offset, size);\n    while (left && !failed) {'),
    ('        size_t cap = 0;\n        char *copy = bounce_alloc(n, &cap);\n        struct fuse_bufvec dst',
     '        fprintf(stderr, "k274 part ino=%llu ci=%u into=%u n=%u\\n", (unsigned long long)ino, '
     '(uint32_t)(pos / cs), into, n);\n'
     '        size_t cap = 0;\n        char *copy = bounce_alloc(n, &cap);\n        struct fuse_bufvec dst'),
])
