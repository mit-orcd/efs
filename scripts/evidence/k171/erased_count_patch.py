#!/usr/bin/env python3
"""erased_count_patch.py [old]: run at the root of a THROWAWAY copy of d623f15cb (with `old`) or of a tree with the
fix, then build. At each walk of the reclaim count that found nothing, the client prints one line per whole chunk then
dirty and unclaimed: `k171e-erased` before the fix (its count is erased), `k171e-kept` or `k171e-dropped` after it.
"""
import sys
from pathlib import Path
def sub(p, a, b):
    p = Path(p); t = p.read_text(); assert t.count(a) == 1, (str(p), a); p.write_text(t.replace(a, b))
w = 'src/client/write.c'
scan = '''static void k171e_scan(const char *what, uint64_t left)
{
    for (int s2 = 0; s2 < DCACHE_SHARDS; s2++) {
        pthread_mutex_lock(&g_dcache.shard[s2]);
        for (struct dcache_ent *e = g_dcache.dirty_head[s2]; e; e = e->dirty_next)
            if (e->dirty && e->data && e->have_base && !e->reclaim_claimed &&
                dcache_full_overwrite(e->have_base, e->base_gen, e->nrange))
                fprintf(stderr, "k171e-%s ino=%llu ci=%u left=%llu\\n", what, (unsigned long long)e->ino, e->ci,
                        (unsigned long long)left);
        pthread_mutex_unlock(&g_dcache.shard[s2]);
    }
}

static void *dcache_reclaim_main(void *arg)
{
'''
sub(w, 'static void *dcache_reclaim_main(void *arg)\n{\n', scan)
if sys.argv[1:] == ['old']:
    sub(w, '                    __atomic_store_n(&g_reclaim.complete, 0, __ATOMIC_RELAXED);\n                    break;\n',
        '                    k171e_scan("erased", __atomic_exchange_n(&g_reclaim.complete, 0, __ATOMIC_RELAXED));\n                    break;\n')
else:
    sub(w, '                        __atomic_add_fetch(&g_reclaim.complete, left,\n                                           __ATOMIC_SEQ_CST);\n                    break;\n',
        '                        __atomic_add_fetch(&g_reclaim.complete, left,\n                                           __ATOMIC_SEQ_CST), k171e_scan("kept", left);\n                    else\n                        k171e_scan("dropped", left);\n                    break;\n')
