/* dircount KV-DIR PARENT FIRST COUNT          read only: what a stopped store holds of one directory
 * dircount --move N COPY PARENT FIRST COUNT   on a COPY: list it page by page and move N names in between */
#include "efs/kv_lsm.h"
#include "efs/kv_key.h"
#include "efs/kv.h"
#include "efs/meta_apply.h"
#include "efs/dir_layout.h"
#include "efs/common.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static efs_ino_t dir; static unsigned long first, count; static unsigned char *seen;
static unsigned long rows, foreign, twice, home, other;
static void add(const char *n)
{
    char *e; unsigned long v = n[0] == 'f' ? strtoul(n + 1, &e, 10) : ~0ul;
    if (n[0] != 'f' || *e || strlen(n) != 13 || v < first || v >= first + count) { foreign++; printf("  not planned: %s\n", n); return; }
    if (seen[v - first]++) { twice++; if (twice <= 10) printf("  seen again: %s\n", n); }
}
static unsigned long distinct(void) { unsigned long d = 0; for (unsigned long i = 0; i < count; i++) d += seen[i] != 0; return d; }
static int row(void *a, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    uint32_t sh = *(uint32_t *)a; char n[EFS_MAX_NAME]; uint32_t nl = kl - 11; (void)vl;
    if (kl <= 11 || nl >= sizeof(n)) return 0;
    memcpy(n, k + 11, nl); n[nl] = 0; (void)v;
    rows++; if (sh == efs_kv_inode_shard(dir)) home++; else other++;
    add(n); return 0;
}
int main(int c, char **v)
{
    int move = 0; if (c == 7 && !strcmp(v[1], "--move")) { move = atoi(v[2]); v += 2; c -= 2; }
    if (c != 5) return 2;
    dir = strtoull(v[2], 0, 10); first = strtoul(v[3], 0, 10); count = strtoul(v[4], 0, 10); seen = calloc(count, 1);
    struct efs_kv_lsm_cfg cfg = {0};
    struct efs_kv *kv = move ? efs_kv_lsm_open(v[1], &cfg) : efs_kv_lsm_inspect(v[1]);
    if (!kv) { puts("cannot open"); return 1; }
    struct efs_meta_row r; if (efs_meta_apply_get_inode(kv, dir, &r)) { puts("no such directory"); return 1; }
    printf("directory %llu layout=%u (local=%u splitting=%u hashed=%u)\n", (unsigned long long)dir, r.layout,
           EFS_META_LAYOUT_LOCAL, EFS_META_LAYOUT_SPLITTING, EFS_META_LAYOUT_HASHED);
    for (int l = 0; l < 64; l++) {
        uint32_t sh = l ? efs_kv_lane_shard(dir, (uint8_t)l) : efs_kv_inode_shard(dir), pl; uint8_t p[EFS_KV_KEY_MAX];
        if (efs_kv_key_dentry_prefix(sh, dir, p, &pl)) return 1;
        int rc = efs_kv_scan_from(kv, p, pl, NULL, 0, row, &sh); if (rc) { printf("scan rc=%d\n", rc); return 1; }
    }
    printf("stored: name rows=%lu (still in the first place=%lu, in lanes=%lu) different planned names=%lu of %lu, not planned=%lu, stored twice=%lu\n",
           rows, home, other, distinct(), count, foreign, twice);
    memset(seen, 0, count); twice = foreign = 0;
    struct efs_meta_dir_cursor cur; memset(&cur, 0, sizeof cur); static struct efs_meta_dir_ent e[64];
    unsigned long sum = 0, pages = 0; int moved = 0;
    while (!cur.done) {
        uint32_t n = 0; int rc = efs_meta_apply_readdir(kv, dir, &cur, e, 64, &n); if (rc) { printf("list rc=%d\n", rc); return 1; }
        for (uint32_t i = 0; i < n; i++) add(e[i].name);
        sum += n; pages++;
        if (moved < move && cur.src == 0 && pages >= 100) { rc = efs_meta_dir_migrate_one(kv, dir); if (rc) { printf("move rc=%d\n", rc); return 1; } moved++; }
    }
    printf("listed: pages=%lu entries=%lu different names=%lu again=%lu not planned=%lu names moved while listing=%d\n", pages, sum, distinct(), twice, foreign, moved);
    efs_kv_lsm_close(kv); return 0;
}
