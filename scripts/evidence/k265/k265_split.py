#!/usr/bin/env python3
"""K265 split probe, applied after k265_cause.py on the same scratch tree: k265_split.py TREE

Adds, on top of the K265C counters:
  K265S get=N xget=N fetch3=N dup=N dup_unused=N
      get       fragment GETs issued by fetch_mapping (the disk-read units; 2 per fetch normally)
      xget      GETs beyond two per fetch (the third fragment)
      fetch3    fetches that issued more than two GETs
      dup       fetches that started while another fetch of the same chunk was in flight (same process)
      dup_unused  bodies stored by such a fetch and dropped before any byte was delivered
  K265R resident=N resident_unused=N resident_dup_unused=N
      bodies still in the cache at exit, and those never delivered from.
In-flight table: 2^24 byte counters keyed by a hash of (ino, ci); only in-flight keys are set, so
collisions are negligible at 16 readers and 32 readers (a few hundred keys at a time)."""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def sub(name, old, new, count=1):
    p = root / name
    s = p.read_text()
    n = s.count(old)
    assert n == count, (name, n, old[:90])
    p.write_text(s.replace(old, new))


R = 'src/client/read.c'

# enum additions
sub(R, 'K_QRN, K_QRUS };', 'K_QRN, K_QRUS, K_GET, K_XGET, K_FETCH3, K_DUP, K_DUPUNUSED };')

# per-entry duplicate flag
sub(R, '    uint32_t k_used; /* K265: bytes delivered from this body */\n',
    '    uint32_t k_used; /* K265: bytes delivered from this body */\n    uint8_t k_dup;   /* K265: stored by a fetch that overlapped another of the same chunk */\n')

# in-flight table and per-fetch hooks, before the drop helper
sub(R, '/* the body leaves its way; e->k_used bytes were delivered from it */\n',
    r'''static __thread unsigned long long k265_gets;
static __thread int k265_dupf;
static unsigned char k265_inflight[1u << 24];
static void k265_begin(efs_ino_t ino, uint32_t ci)
{
    k265_gets = 0;
    unsigned idx = k265_bit(ino, ci) & ((1u << 24) - 1);
    unsigned char old = __atomic_fetch_add(&k265_inflight[idx], 1, __ATOMIC_RELAXED);
    k265_dupf = old > 0;
    if (k265_dupf)
        atomic_fetch_add(&k265c[K_DUP], 1);
}
static void k265_end(efs_ino_t ino, uint32_t ci)
{
    __atomic_fetch_sub(&k265_inflight[k265_bit(ino, ci) & ((1u << 24) - 1)], 1, __ATOMIC_RELAXED);
    atomic_fetch_add(&k265c[K_GET], k265_gets);
    if (k265_gets > 2) {
        atomic_fetch_add(&k265c[K_FETCH3], 1);
        atomic_fetch_add(&k265c[K_XGET], k265_gets - 2);
    }
}
/* the body leaves its way; e->k_used bytes were delivered from it */
''')

# drop helper: duplicate-unused count, dup argument
sub(R, 'static void k265_dropv(int has, efs_ino_t ino, uint32_t ci, uint32_t elen, uint32_t *k_used, int kind)',
    'static void k265_dropv(int has, efs_ino_t ino, uint32_t ci, uint32_t elen, uint32_t *k_used, uint8_t dup, int kind)')
sub(R, '        atomic_fetch_add(&k265c[used == 0 ? K_DUNUSED : K_DPART], 1);\n',
    '        atomic_fetch_add(&k265c[used == 0 ? K_DUNUSED : K_DPART], 1);\n        if (used == 0 && dup)\n            atomic_fetch_add(&k265c[K_DUPUNUSED], 1);\n')
p = root / R
s = p.read_text()
assert s.count('&e->k_used, K_') == 4, s.count('&e->k_used, K_')
s = s.replace('&e->k_used, K_', '&e->k_used, e->k_dup, K_')
p.write_text(s)

# stamp the flag where a body is stored
sub(R, '    e->k_used = owned ? 0 : len;\n', '    e->k_used = owned ? 0 : len;\n    e->k_dup = k265_dupf;\n')

# fetch_mapping: wrap the body so every call is bracketed
sub(R, 'static int fetch_mapping(efs_ino_t ino, uint32_t ci, uint8_t *buf, uint32_t len,\n                         const struct efs_chunk_entry *ce, int published)\n{\n',
    'static int fetch_mapping_inner(efs_ino_t ino, uint32_t ci, uint8_t *buf, uint32_t len,\n                               const struct efs_chunk_entry *ce, int published);\n'
    'static int fetch_mapping(efs_ino_t ino, uint32_t ci, uint8_t *buf, uint32_t len,\n                         const struct efs_chunk_entry *ce, int published)\n{\n'
    '    k265_begin(ino, ci);\n'
    '    int rc = fetch_mapping_inner(ino, ci, buf, len, ce, published);\n'
    '    k265_end(ino, ci);\n'
    '    return rc;\n}\n'
    'static int fetch_mapping_inner(efs_ino_t ino, uint32_t ci, uint8_t *buf, uint32_t len,\n'
    '                               const struct efs_chunk_entry *ce, int published)\n{\n')

# GET counts: two per parallel pair, one per inline GET
sub(R, 'static void get_two_parallel(struct frag_get_job *jobs)\n{\n',
    'static void get_two_parallel(struct frag_get_job *jobs)\n{\n    k265_gets += 2;\n')
sub(R, '    struct frag_get_job *j = arg;\n    uint8_t sum[EFS_SUM_SIZE];\n',
    '    struct frag_get_job *j = arg;\n    uint8_t sum[EFS_SUM_SIZE];\n    k265_gets += 1;\n')

# end-of-run summaries
sub(R, '} g_rdcache;\n', '''} g_rdcache;
__attribute__((destructor)) static void k265_resident(void)
{
    unsigned long long res = 0, unused = 0, dup = 0;
    for (uint32_t s = 0; s < RDCACHE_SLOTS; s++)
        for (uint32_t w = 0; w < RDCACHE_WAYS; w++) {
            struct rdcache_ent *e = &g_rdcache.e[s][w];
            if (e->data && !e->pending) {
                res++;
                if (e->k_used == 0) {
                    unused++;
                    if (e->k_dup)
                        dup++;
                }
            }
        }
    fprintf(stderr, "K265R resident=%llu resident_unused=%llu resident_dup_unused=%llu\\n", res, unused, dup);
    fprintf(stderr, "K265S get=%llu xget=%llu fetch3=%llu dup=%llu dup_unused=%llu\\n",
            k265c[K_GET], k265c[K_XGET], k265c[K_FETCH3], k265c[K_DUP], k265c[K_DUPUNUSED]);
}
''')
print('split applied')
