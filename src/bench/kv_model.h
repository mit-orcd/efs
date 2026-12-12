/* efs-kv-bench --model efsd: the store used as one efsd member uses it (src/bench/README.md). */
#ifndef EFS_KV_MODEL_H
#define EFS_KV_MODEL_H
#include "efs/kv.h"
#include <stdint.h>

struct model_cfg {
    int readers;
    double seconds;
    double rate;           /* creates/s offered to the applier; 0 idle, < 0 as fast as it goes */
    uint32_t batch;        /* most entries the applier takes in one cycle */
    uint32_t order;        /* interleaved: clients each filling a directory; 0 random existing dirs; 1 load */
    uint64_t export_every; /* creates between whole-group exports; 0 none; 1 back to back */
    uint64_t seed;         /* request numbers and names of this run */
};

/* The files the reader threads pick from, and the directories of the random order. */
struct model_files {
    uint64_t entries;
    uint32_t ndirs, nbig;
    const uint64_t *base, *ino;
    const uint8_t *gone; /* one bit per entry: unlinked, readers skip it */
};

/* The applier's sequence, for the add, edit and delete phases too: efsd_start(); then per cycle
 * sync_hold, per entry efsd_room / efsd_begin / apply / efsd_end, and efsd_cycle(); efsd_stop()
 * waits for the last barrier and removes the cursor row, so exports do not carry it. */
void efsd_start(struct efs_kv *kv);
uint64_t efsd_room(struct efs_kv *kv, const int *stop); /* returns ns waited */
void efsd_begin(struct efs_kv *kv);
void efsd_end(struct efs_kv *kv, int ok);
void efsd_cycle(struct efs_kv *kv);
void efsd_stop(struct efs_kv *kv);

void model_run(struct efs_kv *kv, const char *path, const struct model_cfg *c, const struct model_files *f);
#endif
