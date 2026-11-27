#!/usr/bin/env python3
"""Logging-only patch for a THROWAWAY copy of the tree (never commit its result):
`instrument.py TREE` makes the packer write one line per pack admission, cancel,
switch failure, segment with pending records and compaction pass to the file
$EFS_PKI_LOG.<node id>, and lets the existing EFS_FAULTS query-dirty counters
(EFS_QUERY_STAGE_TRACE=1) log every 10 s without the 512-record cap. Each anchor
must match exactly once, so a changed source fails here instead of logging less.
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])


def patch(path, pairs):
    p = tree / path
    s = p.read_text()
    for pair in pairs:
        # a pair, or a list of pairs of which exactly one matches (before and after the packer fix);
        # an empty list entry means the anchor may be gone
        alts = pair if isinstance(pair, list) else [pair]
        hits = [a for a in alts if a and s.count(a[0]) == 1]
        assert len(hits) == 1 or (not hits and None in alts), f'{path}: {len(hits)} anchors match:\n{alts[0][0]}'
        if hits:
            s = s.replace(*hits[0])
    p.write_text(s)


HELPERS = r'''#define STAT_ADD(f, n) __atomic_fetch_add(&pk.st.f, (n), __ATOMIC_RELAXED)
#include <stdarg.h>
static void pki(const char *fmt, ...)
{
    static FILE *f;
    static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
    pthread_mutex_lock(&m);
    const char *base = getenv("EFS_PKI_LOG");
    if (!f && base && pk.s) {
        char path[512];
        snprintf(path, sizeof(path), "%s.%u", base, pk.s->id);
        f = fopen(path, "a");
    }
    if (f) {
        struct timespec ts;
        clock_gettime(CLOCK_REALTIME, &ts);
        fprintf(f, "%lld.%03ld ", (long long)ts.tv_sec, ts.tv_nsec / 1000000);
        va_list ap;
        va_start(ap, fmt);
        vfprintf(f, fmt, ap);
        va_end(ap);
        fputc('\n', f);
        fflush(f);
    }
    pthread_mutex_unlock(&m);
}
'''

SRC = ('        { struct efs_pack_ledger_usage uu; efs_pack_ledger_usage(&o->ledger, &uu);\n'
       '          if (nfiles - before == uu.live) drained++;\n'
       '          if (pat < (int)sizeof(pl) - 80) pat += snprintf(pl + pat, sizeof(pl) - pat, " %llx:%u:%u/%u:%u:%u%s",\n'
       '              (unsigned long long)o->ledger.segment_id, (unsigned)(uu.live_bytes * 100 / uu.total_bytes),\n'
       '              nfiles - before, uu.live, why_lease, why_gone, why_full ? "F" : ""); }\n')

patch('src/server/packer.c', [
    ('#define STAT_ADD(f, n) __atomic_fetch_add(&pk.st.f, (n), __ATOMIC_RELAXED)\n', HELPERS),
    # every cancel, with the proposal's result
    [(f'    {how}pk_propose(group, cmd, sizeof(cmd));\n}}',
      '    int rc = pk_propose(group, cmd, sizeof(cmd));\n'
      f'    pki("cancel g=%u id=%llx rc=%d", group, (unsigned long long)id, rc);\n{end}}}')
     for how, end in (('(void)', ''), ('return ', '    return rc;\n'))],
    [('    for (uint32_t i = 0; i < n; i++) { pk_cancel(group, ids[i], gens[i]); STAT_ADD(abandoned, 1); }',
      '    for (uint32_t i = 0; i < n; i++) { pki("abandon g=%u term=%llu id=%llx", group, (unsigned long long)term,'
      ' (unsigned long long)ids[i]); pk_cancel(group, ids[i], gens[i]); STAT_ADD(abandoned, 1); }'),
     ('i < n && pk_cancel(group, ids[i], gens[i]) == EFS_OK; i++)',
      'i < n && (pki("abandon g=%u term=%llu id=%llx", group, (unsigned long long)term, (unsigned long long)ids[i]),'
      ' pk_cancel(group, ids[i], gens[i])) == EFS_OK; i++)'),
     ('        if (pk_cancel(group, ids[i], gens[i]) == EFS_OK)',
      '        pki("abandon g=%u term=%llu id=%llx", group, (unsigned long long)term, (unsigned long long)ids[i]);\n'
      '        if (pk_cancel(group, ids[i], gens[i]) == EFS_OK)')],
    # admission result
    ('        if (efs_pack_object_encode(o, cmd + 2, EFS_PACK_OBJECT_MAX_BYTES, &olen) != EFS_OK ||\n'
     '            pk_propose(group, cmd, (uint32_t)(2 + olen)) != EFS_OK) {\n',
     '        int arc = efs_pack_object_encode(o, cmd + 2, EFS_PACK_OBJECT_MAX_BYTES, &olen);\n'
     '        if (arc == EFS_OK) arc = pk_propose(group, cmd, (uint32_t)(2 + olen));\n'
     '        { uint64_t b = 0; for (uint32_t i = 0; i < n; i++) b += rec[i].len;\n'
     '          pki("admit g=%u term=%llu id=%llx n=%u bytes=%llu cold=%u rc=%d", group, (unsigned long long)term,\n'
     '              (unsigned long long)id, n, (unsigned long long)b, flags, arc); }\n'
     '        if (arc != EFS_OK) {\n'),
    ('        (void)pk_propose(group, swire, (uint32_t)(1 + wl));\n',
     '        int src = pk_propose(group, swire, (uint32_t)(1 + wl));\n'
     '        if (src != EFS_OK) pki("switch-rc g=%u id=%llx members=%u rc=%d", group, (unsigned long long)id, m, src);\n'),
    ('    if (live_total < n) pk_cancel(group, id, gen);\n',
     '    if (live_total < n) { pki("short g=%u id=%llx live=%u of=%u", group, (unsigned long long)id, live_total, n);'
     ' pk_cancel(group, id, gen); }\n'),
    # per summary: pending segments, and holed segments by live share
    ('struct pk_fsum { uint64_t segs, live, dead, total, holes, small; struct efs_pack_object tmp; };',
     'struct pk_fsum { uint64_t segs, live, dead, total, holes, small; uint64_t pend, pend_segs, hist[10], histdead[10];'
     ' uint8_t g; struct efs_pack_object tmp; };'),
    ('    if (u2.live && u2.dead_bytes) f->holes++;\n',
     '    if (u2.pending) {\n'
     '        f->pend += u2.pending_bytes; f->pend_segs++;\n'
     '        pki("pending g=%u id=%llx pending=%u count=%u bytes=%llu owner_node=%u owner_term=%u", f->g,\n'
     '            (unsigned long long)f->tmp.ledger.segment_id, u2.pending, f->tmp.ledger.count,\n'
     '            (unsigned long long)u2.pending_bytes,\n'
     '            (f->tmp.ledger.owner.client_uuid[9] << 8) | f->tmp.ledger.owner.client_uuid[10],\n'
     '            f->tmp.ledger.owner.session_epoch);\n'
     '    }\n'
     '    if (u2.live && u2.dead_bytes) { unsigned d = (unsigned)(u2.live_bytes * 10 / (u2.total_bytes + 1));\n'
     '        f->hist[d]++; f->histdead[d] += u2.dead_bytes; }\n'
     '    if (u2.live && u2.dead_bytes) f->holes++;\n'),
    ('        if (fs && efs_kv_lsm_scan_yield(kv, sp, 3, 128, pk_fsum_cb, fs) >= 0) {\n',
     '        if (fs) fs->g = group;\n'
     '        if (fs && efs_kv_lsm_scan_yield(kv, sp, 3, 128, pk_fsum_cb, fs) >= 0) {\n'
     '            { char h[512]; int at = 0;\n'
     '              for (int d = 0; d < 10; d++) at += snprintf(h + at, sizeof(h) - at, " %llu/%llu",\n'
     '                  (unsigned long long)fs->hist[d], (unsigned long long)(fs->histdead[d] >> 10));\n'
     '              pki("fsum g=%u term=%llu active=%llu total=%llu live=%llu dead=%llu pend=%llu pend_segs=%llu holes=%llu small=%llu hist%s",\n'
     '                  group, (unsigned long long)term, (unsigned long long)fs->segs, (unsigned long long)fs->total,\n'
     '                  (unsigned long long)fs->live, (unsigned long long)fs->dead, (unsigned long long)fs->pend,\n'
     '                  (unsigned long long)fs->pend_segs, (unsigned long long)fs->holes, (unsigned long long)fs->small, h); }\n'),
    # compaction: eligible count, per-source take, pass timing
    [('struct pk_cscan { struct pk_seg *s; uint32_t n, small; uint64_t now; struct efs_pack_object tmp; };',
      'struct pk_cscan { struct pk_seg *s; uint32_t n, small; uint64_t now; uint32_t eligible; struct efs_pack_object tmp; };'),
     ('struct pk_cscan { struct pk_seg *s; uint32_t n, small; uint64_t now; const struct pk_stuck *stuck; uint32_t nstuck;',
      'struct pk_cscan { struct pk_seg *s; uint32_t n, small, eligible; uint64_t now; const struct pk_stuck *stuck; uint32_t nstuck;')],
    ('    if (!holes && !small) return 0;\n',
     '    if (!holes && !small) return 0;\n    c->eligible++;\n'),
    [(f'    uint32_t used_segs = 0{more};\n    for (uint32_t si',
      f'    uint32_t used_segs = 0{more};\n    uint64_t t_scanned = pk_now_ns();\n    char pl[8192]; int pat = 0; pl[0] = 0;\n'
      '    uint32_t drained = 0, visited = 0;\n    for (uint32_t si') for more in ('', ', last_used = 0')],
    [(f'        uint32_t before = nfiles{more};\n',
      f'        uint32_t before = nfiles{more}, why_gone = 0, why_lease = 0, why_full = 0;\n        visited++;\n')
     for more in ('', ', used_before = used, data_before = data_used')],
    [('            if (used + EFS_PACK_RECORD_BYTES + ref.len > EFS_SEGMENT_MAX_SIZE) break;\n',
      '            if (used + EFS_PACK_RECORD_BYTES + ref.len > EFS_SEGMENT_MAX_SIZE) { why_full = 1; break; }\n'), None],
    ('                efs_pack_ref_encode(&ref, y) != EFS_OK || memcmp(x, y, sizeof(x)) ||\n'
     '                efs_lease_any(kv, ref.ino, ref.inode_generation) != 0) continue;\n',
     '                efs_pack_ref_encode(&ref, y) != EFS_OK || memcmp(x, y, sizeof(x))) { why_gone++; continue; }\n'
     '            if (efs_lease_any(kv, ref.ino, ref.inode_generation) != 0) { why_lease++; continue; }\n'),
    # one entry per source read, with what was taken of it (before a source taken in part is dropped)
    [(old, old + SRC) for old in ('        if (nfiles > before) used_segs++;\n',
                                  '        else pass_over[npassed++] = o->ledger.segment_id;\n')] +
    [(old, SRC + old) for old in ('        if (nfiles - before == use.live) { used_segs++; last_used = si; }\n',)],
    ('        efs_telemetry_log(0, "packer: compact group=%u sources=%u moved=%u/%u\\n", group, used_segs, moved, nfiles);\n'
     '    }\n',
     '        efs_telemetry_log(0, "packer: compact group=%u sources=%u moved=%u/%u\\n", group, used_segs, moved, nfiles);\n'
     '    }\n'
     '    pki("pass g=%u eligible=%u kept=%u small=%u top_holes=%d visited=%u used=%u drained=%u files=%u worth=%d moved=%u "\n'
     '        "scan_ms=%llu rest_ms=%llu src(id:livepct:taken/live:leased:gone)%s", group, sc.eligible, sc.n, sc.small,\n'
     '        sc.s[0].holes, visited, used_segs, drained, nfiles, worth, moved,\n'
     '        (unsigned long long)((t_scanned - sc.now) / 1000000ull),\n'
     '        (unsigned long long)((pk_now_ns() - t_scanned) / 1000000ull), pl);\n'),
])

patch('src/kv/kv_lsm.c', [
    ('    if(l->dirty_trace_enabled && l->dirty_trace_records<512) {',
     '    if(l->dirty_trace_enabled) {'),
    ('            if(now-l->dirty_trace_ms>=1000) {', '            if(now-l->dirty_trace_ms>=10000) {'),
])
print('instrumented', tree)
