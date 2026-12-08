#!/usr/bin/env python3
"""A11-G census probe: patch src/client/write.c of a scratch copy (never committed). usage: probe.py TREE

With A11G_OUT=FILE, efs-fuse appends one line per fragment-set upload: `why L new ndelta ino ci`.
why: 0 span; full image because 1 unconditional base, 2 not exactly one dirty range, 3 the range is the whole chunk,
4 eight-entry chain full, 5 packed file past the threshold, 6 overlaps a committed span, 7 whole-chunk overwrite,
8 replay of a refused span, 9 replay as a full image, 10 chain filled under the PUT. L is the span length (0: full).
new: the table had no committed bytes for the chunk. ndelta: spans on the chunk before this PUT."""
import sys
from pathlib import Path

path = Path(sys.argv[1]) / 'src/client/write.c'
src = path.read_text()


def sub(old, new, count=1):
    global src
    if src.count(old) != count:
        sys.exit('probe: anchor found %d times, want %d: %r' % (src.count(old), count, old))
    src = src.replace(old, new)


# ponytail-sized: one reason byte per chunk hash; the workloads have one writer, so no two PUTs of a chunk race.
sub('static int chunk_obs_has_live_spans(const struct efs_chunk_entry *obs)\n{', '''static uint8_t a11g_why[1u << 20];
#define A11G(ino, ci) a11g_why[((uint64_t)(ino) * 8191u + (ci)) & ((1u << 20) - 1)]
static void a11g_log(efs_ino_t ino, uint32_t ci, int span, uint32_t len)
{
    static FILE *f;
    static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
    struct efs_chunk_entry ce;
    const char *p = getenv("A11G_OUT");
    if (!p)
        return;
    memset(&ce, 0, sizeof(ce));
    int have = export_chunk_copy(ino, ci, &ce) == 0;
    pthread_mutex_lock(&m);
    if (!f && (f = fopen(p, "a")))
        setvbuf(f, NULL, _IOLBF, 0);
    if (f)
        fprintf(f, "%d %u %d %u %llu %u\\n", span ? 0 : A11G(ino, ci), span ? len : 0,
                !have || (!ce.generation && !ce.ndelta), have ? ce.ndelta : 0, (unsigned long long)ino, ci);
    pthread_mutex_unlock(&m);
}

static int chunk_obs_has_live_spans(const struct efs_chunk_entry *obs)
{''')
# every upload passes here once its three fragments are stored
sub('''    efs_buf_free(parity, frag_len);
    if (rc != EFS_OK)
        return rc;
''', '''    efs_buf_free(parity, frag_len);
    if (rc != EFS_OK)
        return rc;
    a11g_log(ino, ci, span, delta_len);
''')
sub('''    if (bg == EFS_CHUNK_BASE_UNCOND || nrange != 1 || !roff || !rlen ||
        rlen[0] == 0 || (uint64_t)roff[0] + rlen[0] > len || rlen[0] >= len)
        return;
''', '''    A11G(ino, ci) = bg == EFS_CHUNK_BASE_UNCOND ? 1 : nrange != 1 ? 2 : 3;
    if (bg == EFS_CHUNK_BASE_UNCOND || nrange != 1 || !roff || !rlen ||
        rlen[0] == 0 || (uint64_t)roff[0] + rlen[0] > len || rlen[0] >= len)
        return;
''')
sub('''        if (ce.ndelta >= EFS_CHUNK_DELTA_MAX)
            return;
''', '''        A11G(ino, ci) = 4;
        if (ce.ndelta >= EFS_CHUNK_DELTA_MAX)
            return;
        A11G(ino, ci) = 5;
''')
sub('''        for (uint32_t i = 0; i < ce.ndelta; ++i) {
            const struct efs_chunk_delta *d = &ce.deltas[i];
            if (mine_gen''', '''        A11G(ino, ci) = 6;
        for (uint32_t i = 0; i < ce.ndelta; ++i) {
            const struct efs_chunk_delta *d = &ce.deltas[i];
            if (mine_gen''')
sub('    if (!dcache_full_overwrite(have_base, bg, nrange) && doff && dlen)\n',
    '    A11G(ino, ci) = 7;\n    if (!dcache_full_overwrite(have_base, bg, nrange) && doff && dlen)\n')
sub('        if (full)\n            doff = dlen = 0;\n',
    '        A11G(ino, ci) = 7;\n        if (full)\n            doff = dlen = 0;\n')
sub('    rc = dcache_put_now(ino, ci, img, len, committed,',
    '    A11G(ino, ci) = 8;\n    rc = dcache_put_now(ino, ci, img, len, committed,')
sub('    rc = dcache_put_now(ino, ci, base, len, bg, seq, end, 0, 0,',
    '    A11G(ino, ci) = 9;\n    rc = dcache_put_now(ino, ci, base, len, bg, seq, end, 0, 0,')
sub('''                return dcache_put_now_budgeted(ino, ci, chunk, chunk_size, base_gen,''',
    '''                return A11G(ino, ci) = 10, dcache_put_now_budgeted(ino, ci, chunk, chunk_size, base_gen,''')
path.write_text(src)
print('probe applied')
