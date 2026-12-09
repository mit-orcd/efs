#!/usr/bin/env python3
"""K280: test-build-only step timers for ftruncate. usage: trunc_probe.py TREE. Edits a scratch copy of devel 05681147c
(never the product): every step of efs_fuse_truncate_ino, efs_fuse_truncate_run, efs_append_flush_report_run and
resize_file prints `k280 <wall us> <step> ...` to the mount's stderr. Each replaced text must occur exactly once."""
import sys
from pathlib import Path

HDR = '''#ifndef K280_PROBE_H
#define K280_PROBE_H
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include <sys/syscall.h>
static inline unsigned long long k280_us(void){struct timespec t;clock_gettime(CLOCK_REALTIME,&t);return (unsigned long long)t.tv_sec*1000000ull+t.tv_nsec/1000;}
#define K280(...) do{fprintf(stderr,"k280 %llu t%ld ",k280_us(),(long)syscall(SYS_gettid));fprintf(stderr,__VA_ARGS__);fputc('\\n',stderr);}while(0)
#endif
'''

EDITS = {
 'src/server/raft_host.c': [
  ('static void host_pins_finish(struct efs_raft_host *h, efs_ino_t ino)\n{\n',
   'static void host_pins_finish(struct efs_raft_host *h, efs_ino_t ino)\n{\n    efs_telemetry_log(0, "k280 pins-finish-begin ino=%llu\\n", (unsigned long long)ino);\n'),
  ('        if (efs_txn_decision_get(h->kv, shard, &t[i], &decision) != EFS_OK ||\n            (decision != EFS_TXN_COMMIT && decision != EFS_TXN_ABORT))\n            continue; /* undecided',
   '        int k280_g = efs_txn_decision_get(h->kv, shard, &t[i], &decision);\n        efs_telemetry_log(0, "k280 pin %u/%u get_rc=%d decision=%d parts=%u born_ns=%llu\\n", i, n, k280_g, decision, parts[i].n, (unsigned long long)txid_ns(&t[i]));\n        if (k280_g != EFS_OK ||\n            (decision != EFS_TXN_COMMIT && decision != EFS_TXN_ABORT))\n            continue; /* undecided'),
  ('        APPLY_LOG("raft-host: truncate-pin-finish ino=%llu dec=%d rc=%d\\n",\n                  (unsigned long long)ino, decision, rc);\n',
   '        APPLY_LOG("raft-host: truncate-pin-finish ino=%llu dec=%d rc=%d\\n",\n                  (unsigned long long)ino, decision, rc);\n        efs_telemetry_log(0, "k280 pin-drive %u/%u dec=%d rc=%d\\n", i, n, decision, rc);\n'),
 ],
 'src/client/efs_fuse/delegation.c': [
  ('static int quiesce(struct efs_file_delegation *f, struct efs_wait *w)\n{\n',
   '#include "efs/k280_probe.h"\nstatic int quiesce(struct efs_file_delegation *f, struct efs_wait *w)\n{\n    K280("quiesce-begin ino=%llu admitted=%u", (unsigned long long)f->ino, f->admitted);\n'),
  ('    int rc = quiesce(f, w);\n    if (rc == EFS_OK) {\n        struct efs_unknown_report removed = {0};',
   '    K280("answer-begin ino=%llu phase=%d rev=%llu", (unsigned long long)f->ino, v->phase, (unsigned long long)v->revision);\n    int rc = quiesce(f, w);\n    K280("quiesce-end rc=%d", rc);\n    if (rc == EFS_OK) {\n        struct efs_unknown_report removed = {0};'),
  ('        rc = efs_append_flush_report("delegation", f->ino);\n        efs_reclaimed_report = previous;\n',
   '        rc = efs_append_flush_report("delegation", f->ino);\n        K280("answer-flush-report-end rc=%d", rc);\n        efs_reclaimed_report = previous;\n'),
  ('    rc = recall_apply(f, id, action, p.revision, w);\n    if (mark && rc == EFS_ERR_STALE)',
   '    K280("answer-apply-begin action=%u rev=%llu", action, (unsigned long long)p.revision);\n    rc = recall_apply(f, id, action, p.revision, w);\n    K280("answer-apply-end action=%u rc=%d", action, rc);\n    if (mark && rc == EFS_ERR_STALE)'),
  ('        int answered = !stop && reconcile(f, 0, closing) == EFS_OK;\n',
   '        K280("drain-begin ino=%llu closing=%d", (unsigned long long)f->ino, closing);\n        int answered = !stop && reconcile(f, 0, closing) == EFS_OK;\n        K280("drain-end ino=%llu answered=%d", (unsigned long long)f->ino, answered);\n'),
  ('        int rc = efs_client_delegation_next(g + 1, &id, &cursor, &gen);\n',
   '        int rc = efs_client_delegation_next(g + 1, &id, &cursor, &gen);\n        if (rc != EFS_OK || cursor || efs_wait_now_ms() - asked > 1500)\n            K280("watcher g=%u next rc=%d cursor=%llu waited_ms=%llu", g, rc, (unsigned long long)cursor, (unsigned long long)(efs_wait_now_ms() - asked));\n'),
  ('    struct efs_delegation_view v;\n    int rc = efs_client_delegation_view(b->ino, b->generation, &b->id, &v);\n    if (election_in_progress(rc))\n        return METADATA_WAIT;\n',
   '    struct efs_delegation_view v;\n    uint64_t k280_t0 = efs_wait_now_ms();\n    int rc = efs_client_delegation_view(b->ino, b->generation, &b->id, &v);\n    { static __thread uint64_t lastrev, lastph; if (rc != EFS_OK || v.revision != lastrev || (uint64_t)v.phase != lastph || efs_wait_now_ms() - k280_t0 > 200) { K280("md-step view rc=%d ms=%llu rev=%llu phase=%d barrier=%d owner=%d grant=%llu fenced=%d/%d err=%d", rc, (unsigned long long)(efs_wait_now_ms() - k280_t0), (unsigned long long)v.revision, v.phase, v.barrier, v.owner, (unsigned long long)v.grant, v.owner_fenced, v.barrier_fenced, v.error); lastrev = v.revision; lastph = (uint64_t)v.phase; } }\n    if (election_in_progress(rc))\n        return METADATA_WAIT;\n'),
  ('        rc = efs_client_delegation_apply(b->ino, b->generation, &b->id,\n                                         EFS_DELEG_BARRIER_BEGIN, v.revision, !!reading);\n',
   '        K280("md-step barrier-begin rev=%llu", (unsigned long long)v.revision);\n        rc = efs_client_delegation_apply(b->ino, b->generation, &b->id,\n                                         EFS_DELEG_BARRIER_BEGIN, v.revision, !!reading);\n        K280("md-step barrier-begin-end rc=%d", rc);\n'),
 ],
 'src/client/efs_fuse/namespace.c': [
  ('static int efs_fuse_truncate_run(fuse_ino_t ino, off_t size,\n                                 struct fuse_file_info *fi)\n{\n',
   '#include "efs/k280_probe.h"\nstatic int efs_fuse_truncate_run(fuse_ino_t ino, off_t size,\n                                 struct fuse_file_info *fi)\n{\n    K280("run-begin ino=%llu size=%llu fi=%d", (unsigned long long)ino, (unsigned long long)size, fi && fi->fh);\n'),
  ('    int prc = fuse_kill_privileges(ino);\n',
   '    K280("kill-privileges-begin");\n    int prc = fuse_kill_privileges(ino);\n    K280("kill-privileges-end rc=%d", prc);\n'),
  ('    int rc = efs_append_flush_report("truncate", (efs_ino_t)ino);\n    if (rc == EFS_OK)\n        rc = efs_client_truncate((efs_ino_t)ino, (uint64_t)size);\n',
   '    K280("flush-report-begin deadline_left_ms=%lld", (long long)efs_client_rpc_deadline_ms() - (long long)stats_now_ms());\n    int rc = efs_append_flush_report("truncate", (efs_ino_t)ino);\n    K280("flush-report-end rc=%d", rc);\n    if (rc == EFS_OK)\n        rc = efs_client_truncate((efs_ino_t)ino, (uint64_t)size);\n    K280("client-truncate-end rc=%d", rc);\n'),
  ('    efs_client_rpc_set_deadline_ms(deadline);\n    struct efs_metadata_barrier barrier = {0};\n    struct efs_inode row;\n    int rc = efs_client_stat_refresh(ino, &row);\n    if (rc == EFS_OK)\n        rc = efs_metadata_begin(&barrier, &row, 0);\n',
   '    efs_client_rpc_set_deadline_ms(deadline);\n    struct efs_metadata_barrier barrier = {0};\n    struct efs_inode row;\n    K280("truncate-ino-begin ino=%llu size=%llu", (unsigned long long)ino, (unsigned long long)size);\n    int rc = efs_client_stat_refresh(ino, &row);\n    K280("stat-refresh-end rc=%d size=%llu", rc, (unsigned long long)row.size);\n    if (rc == EFS_OK)\n        rc = efs_metadata_begin(&barrier, &row, 0);\n    K280("metadata-begin-end rc=%d", rc);\n'),
  ('    int end = efs_metadata_end(&barrier);\n',
   '    K280("truncate-run-end rc=%d", rc);\n    int end = efs_metadata_end(&barrier);\n    K280("metadata-end-end rc=%d", end);\n'),
 ],
 'src/client/efs_fuse/append.c': [
  ('    rc = efs_wb_sync_ino(ino);\n    if (rc != EFS_OK) {\n        fprintf(stderr, "flush-prepare-fail ino=%llu stage=writeback',
   '    K280("flush-run-begin ino=%llu", (unsigned long long)ino);\n    rc = efs_wb_sync_ino(ino);\n    K280("wb-sync-end rc=%d", rc);\n    if (rc != EFS_OK) {\n        fprintf(stderr, "flush-prepare-fail ino=%llu stage=writeback'),
  ('    if(profile)t2=stats_now_ms();\n    rc = efs_dcache_flush_ino(ino);\n    if(profile)t3=stats_now_ms();\n    if (rc == EFS_OK)\n        rc = efs_client_report_dirty_ino(ino, 1);\n',
   '    if(profile)t2=stats_now_ms();\n    K280("append-lock-end rc=%d", rc);\n    rc = efs_dcache_flush_ino(ino);\n    K280("dcache-flush-end rc=%d", rc);\n    if(profile)t3=stats_now_ms();\n    if (rc == EFS_OK)\n        rc = efs_client_report_dirty_ino(ino, 1);\n    K280("report-dirty-end rc=%d", rc);\n'),
  ('    if (!efs_ino_has_unpublished(ino))\n        return EFS_OK;\n    if (efs_client_rpc_past_deadline()) {',
   '    int k280_up = efs_ino_has_unpublished(ino);\n    K280("flush-run-unpublished=%d wb_pending=%d", k280_up, (int)efs_wb_pending(ino));\n    if (!k280_up)\n        return EFS_OK;\n    if (efs_client_rpc_past_deadline()) {'),
  ('static int efs_ino_has_unpublished(efs_ino_t ino)\n{',
   '#include "efs/k280_probe.h"\nstatic int efs_ino_has_unpublished(efs_ino_t ino)\n{'),
 ],
 'src/client/ops.c': [
  ('static int resize_file(efs_ino_t ino, uint64_t size, int grow_only)\n{\n',
   '#include "efs/k280_probe.h"\nstatic int resize_file(efs_ino_t ino, uint64_t size, int grow_only)\n{\n    K280("resize-begin ino=%llu size=%llu", (unsigned long long)ino, (unsigned long long)size);\n'),
  ('    int report_rc = efs_client_report_dirty_ino(ino, 1);\n    if (report_rc != EFS_OK)\n        return report_rc;\n',
   '    K280("resize-report-begin");\n    int report_rc = efs_client_report_dirty_ino(ino, 1);\n    K280("resize-report-end rc=%d", report_rc);\n    if (report_rc != EFS_OK)\n        return report_rc;\n'),
  ('        rc = efs_client_rpc_getattr(g_client.export_id, ino, &seen);\n        if (rc != EFS_OK)\n            break;\n',
   '        K280("getattr-begin");\n        rc = efs_client_rpc_getattr(g_client.export_id, ino, &seen);\n        K280("getattr-end rc=%d rev=%llu size=%llu", rc, (unsigned long long)seen.revision, (unsigned long long)seen.size);\n        if (rc != EFS_OK)\n            break;\n'),
  ('                                    0, 0, 0, size, sec, nsec, 0, 0, expect, &out);\n        if (rc != EFS_ERR_STALE',
   '                                    0, 0, 0, size, sec, nsec, 0, 0, expect, &out);\n        K280("setattr-end rc=%d", rc);\n        if (rc != EFS_ERR_STALE'),
 ],
}

tree = Path(sys.argv[1])
(tree / 'include/efs/k280_probe.h').write_text(HDR)
for rel, edits in EDITS.items():
    p = tree / rel
    s = p.read_text()
    for old, new in edits:
        assert s.count(old) == 1, (rel, s.count(old), old[:70])
        s = s.replace(old, new)
    p.write_text(s)
print('probe applied to', tree)
