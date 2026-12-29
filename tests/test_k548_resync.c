/* K548 red unit: a resync must leave the member's store equal to the source by point lookup.
 * The member's store is planted with two level-1 segments over one key range (keys 300..599 in both, different
 * values; as scripts/evidence/k543/pair_merge.c on claude/k543-cell), so point lookup and a scan disagree. The
 * source holds what the member's full scan shows, so the two exports are equal and the import writes nothing.
 * Exit 1 while a point lookup differs after the import. The last figure is the same image installed into an
 * empty store, for comparison: that is what a rebuild of the member would do.
 * Not in the Makefile: it shows the defect in the import. The proposed fix does not change the import, so this
 * stays red under it; that fix's own red-before is a three-member cell (not run). From the root:
 *   echo 'int efs_log_timestamps_enabled(void){return 0;}' > /tmp/logstub.c
 *   cc -std=c99 -D_GNU_SOURCE -w -Iinclude -Isrc/common -Ideps/blake3 -I. -o /tmp/k548 tests/test_k548_resync.c \
 *     src/kv/*.c src/meta/*.c src/meta/meta_apply/*.c src/common/{common,publication,publication_ack,packed_segment,\
 *     pack_ledger,packed_reader,frag_record,telemetry,settings,record_decode,request_receipt,metrics,batch_obs,\
 *     checksum,membership,version}.c src/data/erasure.c src/sim/opid.c /tmp/logstub.c deps/blake3/blake3.c \
 *     deps/blake3/blake3_dispatch.c deps/blake3/blake3_portable.c deps/blake3/blake3_neon.c && mkdir /tmp/k548d && /tmp/k548 /tmp/k548d */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/kv_snap.h"
#include "../src/kv/kv_lsm_internal.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

static struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 64u << 20, .l0_max = 512};

static void key(uint32_t i, uint8_t *k, uint32_t *kl)
{
    assert(efs_kv_key_inode(5, i + 10, k, kl) == EFS_OK);
}

static void segment(const char *dir, unsigned long long seq, uint32_t from, char fill)
{
    char path[512];
    snprintf(path, sizeof(path), "%s/seg-1-%010llu.sst", dir, seq);
    struct kv_seg_w *w;
    assert(kv_seg_w_open(path, &w) == EFS_OK);
    for (uint32_t i = from; i < from + 600; i++) {
        uint8_t k[EFS_KV_KEY_MAX], v[100];
        uint32_t kl = 0;
        key(i, k, &kl);
        memset(v, fill, sizeof(v));
        assert(kv_seg_w_add(w, KV_OP_PUT, k, kl, v, sizeof(v)) == EFS_OK);
    }
    assert(kv_seg_w_finish(w) == EFS_OK);
}

/* The two segments listed in the MANIFEST of the empty store. */
static void list_pair(const char *dir)
{
    char path[512], text[4096] = "", line[256];
    unsigned long long h = 1469598103934665603ull, rows = 0;
    int header = 1;
    snprintf(path, sizeof(path), "%s/MANIFEST", dir);
    FILE *f = fopen(path, "r");
    assert(f);
    while (fgets(line, sizeof(line), f) && strncmp(line, "END ", 4)) {
        strcat(text, line);
        rows += !header;
        header = 0;
    }
    fclose(f);
    strcat(text, "1 9000001\n1 9000002\n");
    rows += 2;
    for (const char *p = text; *p; p++)
        h = (h ^ (uint8_t)*p) * 1099511628211ull;
    f = fopen(path, "w");
    assert(f);
    fprintf(f, "%sEND %llu %016llx\n", text, rows, h);
    assert(fclose(f) == 0);
}

static int copy_row(void *arg, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    assert(efs_kv_put(arg, k, kl, v, vl) == EFS_OK);
    return 0;
}

static void image(struct efs_kv *kv, const char *path, uint32_t *len)
{
    uint8_t *data = NULL;
    assert(efs_kv_group_export(kv, 0, 16u << 20, &data, len) == EFS_OK); /* shard 5 is odd: group 0 */
    FILE *f = fopen(path, "wb");
    assert(f && fwrite(data, 1, *len, f) == *len && fclose(f) == 0);
    free(data);
}

/* Keys whose point lookup differs between the two stores (missing counts). */
static int differ(struct efs_kv *a, struct efs_kv *b)
{
    int n = 0;
    for (uint32_t i = 0; i < 900; i++) {
        uint8_t k[EFS_KV_KEY_MAX], va[128], vb[128];
        uint32_t kl = 0, al = sizeof(va), bl = sizeof(vb);
        key(i, k, &kl);
        int ra = efs_kv_get(a, k, kl, va, &al), rb = efs_kv_get(b, k, kl, vb, &bl);
        n += ra != rb || (!ra && (al != bl || memcmp(va, vb, al)));
    }
    return n;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    int bad = 0;
    for (int high = 0; high < 2; high++) {
        char member[256], source[256], in[300], local[300];
        snprintf(member, sizeof(member), "%s/member%d", argv[1], high);
        snprintf(source, sizeof(source), "%s/source%d", argv[1], high);
        snprintf(in, sizeof(in), "%s.image", source);
        snprintf(local, sizeof(local), "%s.image", member);
        struct efs_kv *kv = efs_kv_lsm_open(member, &cfg);
        assert(kv);
        efs_kv_lsm_close(kv);
        segment(member, 9000001, 0, high ? 'o' : 'N');
        segment(member, 9000002, 300, high ? 'N' : 'o');
        list_pair(member);
        struct efs_kv *m = efs_kv_lsm_open(member, &cfg), *s = efs_kv_lsm_open(source, &cfg);
        assert(m && s && efs_kv_scan(m, copy_row, s) >= 0);
        int before = differ(m, s), done = 0;
        uint32_t il = 0, ll = 0;
        uint64_t diff = 0;
        image(s, in, &il);
        image(m, local, &ll);
        struct efs_kv_import *im = NULL;
        assert(efs_kv_import_open(m, 0, in, local, &im) == EFS_OK);
        while (!done)
            assert(efs_kv_import_step(im, &done) == EFS_OK);
        efs_kv_import_stat(im, NULL, NULL, NULL, &diff);
        efs_kv_import_close(im);
        int after = differ(m, s);
        printf("newer values in the %s segment: point lookups differing from the source %d before the resync, %d "
               "after; rows written %llu\n", high ? "higher" : "lower", before, after, (unsigned long long)diff);
        bad += after;
        /* the same source image into an empty store */
        char fresh[256], empty[300];
        snprintf(fresh, sizeof(fresh), "%s/fresh%d", argv[1], high);
        snprintf(empty, sizeof(empty), "%s.image", fresh);
        struct efs_kv *f = efs_kv_lsm_open(fresh, &cfg);
        assert(f);
        uint32_t el = 0;
        image(f, empty, &el);
        assert(efs_kv_import_open(f, 0, in, empty, &im) == EFS_OK);
        for (done = 0; !done;)
            assert(efs_kv_import_step(im, &done) == EFS_OK);
        efs_kv_import_close(im);
        printf("  into an empty store: point lookups differing %d\n", differ(f, s));
        efs_kv_lsm_close(f);
        efs_kv_lsm_close(m);
        efs_kv_lsm_close(s);
    }
    printf(bad ? "FAIL\n" : "PASS\n");
    return bad != 0;
}
