#ifndef EFS_METRICS_H
#define EFS_METRICS_H
#include <stdint.h>
#include <stdio.h>
/* Process-local durations, inclusive and NOT additive across nested stages or
 * hosts. No identifiers/payloads or unbounded labels. Completed scopes include
 * errors; these counts do not establish successful/durable operations. */
enum efs_metric {
    EM_READ, EM_WRITE, EM_FLUSH, EM_RPC, EM_RPC_POOL, EM_RPC_SEND, EM_RPC_WAIT,
    EM_WRITER_WAIT, EM_WRITER_RUN, EM_RAFT_SYNC, EM_APPLY, EM_FUSE_READ, EM_FUSE_WRITE, EM_FUSE_FSYNC, EM_PROPOSE, EM_VERDICT, EM_N
};
#define EFS_METRIC_BUCKETS 32
#define EFS_METRIC_THREADS 64
#define EFS_METRIC_BATCH 64
struct efs_metric_value { uint64_t calls, samples, us, max_us, bucket[EFS_METRIC_BUCKETS]; };
struct efs_metric_snapshot {
    struct efs_metric_value value[EM_N];
    uint64_t unavailable_threads;
    unsigned active_threads, mode;
};
struct efs_metric_scope { unsigned id; uint64_t start; int enabled; };
/* Startup only: EFS_METRICS=off(default)|counters|sampled|full. Sampled records
 * one duration per64 invocations of each stage per thread. Invalid modes refuse.
 * Optional EFS_METRICS_PATH creates a NEW private bounded JSON snapshot file.
 * Never point it at an existing evidence file. No reporter if path is absent. */
int efs_metrics_start(void);
void efs_metrics_stop(void);
struct efs_metric_scope efs_metric_begin(enum efs_metric id);
void efs_metric_end(struct efs_metric_scope *scope);
void efs_metrics_flush_thread(void);
void efs_metrics_snapshot(struct efs_metric_snapshot *out);
void efs_metrics_render(FILE *out);
#define EFS_METRIC_SCOPE(id) \
    struct efs_metric_scope efs_metric_scope_ __attribute__((cleanup(efs_metric_end))) = efs_metric_begin(id)
#endif
