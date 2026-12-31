/* D173: a stopped metadata-only member's KV holds no delegation row. usage: d173_meta_scan KVDIR... */
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/kv_snap.h"
#include "../../src/server/metadata_only.h"
#include <assert.h>
#include <stdio.h>

static unsigned long long kinds[256];

static int count(void *ctx, const uint8_t *key, uint32_t len, const uint8_t *value, uint32_t vlen)
{
    (void)ctx; (void)value; (void)vlen;
    if (len >= 3 && !(key[0] == 0xff && key[1] == 0xff)) kinds[key[2]]++; /* ff ff: node-local marks */
    return 0;
}

int main(int argc, char **argv)
{
    assert(argc > 1);
    int images = 0;
    for (int i = 1; i < argc; i++) {
        struct efs_kv_lsm_cfg cfg = {0};
        struct efs_kv *kv = efs_kv_lsm_open(argv[i], &cfg);
        assert(kv && efs_kv_scan_prefix(kv, NULL, 0, count, NULL) == 0);
        /* what an image refusal would look at: this member's own export of each group must pass it */
        struct efs_kv_lsm_view *view;
        assert(efs_kv_lsm_flush(kv) == EFS_OK && efs_kv_lsm_view_pin(kv, &view) == EFS_OK);
        for (int g = 0; g <= 2; g += 2) { /* the two metadata groups */
            char img[4096];
            uint8_t kind = 0;
            snprintf(img, sizeof(img), "%s.scan%d.kvx", argv[i], g);
            assert(efs_kv_lsm_view_export(view, (uint8_t)g, img) == EFS_OK);
            int found = efs_kv_image_find_kind(img, (uint8_t)g, metadata_only_kind_refused, &kind);
            if (found) printf("image of %s group %d: found=%d kind=%u\n", argv[i], g, found, kind);
            assert(!found);
            /* Keep each image beside this run for comparison. */
            images++;
        }
        efs_kv_lsm_view_unpin(view);
        efs_kv_lsm_close(kv);
    }
    printf("images passed=%d\n", images);
    printf("inode=%llu delegation=%llu mirror=%llu event=%llu\n", kinds[EFS_KV_KIND_INODE],
           kinds[EFS_KV_KIND_DELEGATION], kinds[EFS_KV_KIND_DELEGATION_MIRROR], kinds[EFS_KV_KIND_DELEGATION_EVENT]);
    assert(kinds[EFS_KV_KIND_INODE]); /* the scan read something */
    int bad = 0; /* a kind a good store holds must not be one an image is refused for */
    for (int k = 0; k < 256; k++)
        if (kinds[k] && metadata_only_kind_refused((uint8_t)k)) {
            printf("refused kind %d: %llu rows\n", k, kinds[k]);
            bad = 1;
        }
    fflush(stdout);
    assert(!bad);
    assert(!kinds[EFS_KV_KIND_DELEGATION] && !kinds[EFS_KV_KIND_DELEGATION_MIRROR] && !kinds[EFS_KV_KIND_DELEGATION_EVENT]);
    return 0;
}
