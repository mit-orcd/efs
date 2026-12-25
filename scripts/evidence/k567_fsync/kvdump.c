/* kvdump KVDIR PREFIX: writes PREFIX.0 and PREFIX.2, the two groups' rows as an image would carry them. Run on a
 * copy of a stopped member's mdraft/kv. Link with the tree's libefs.a. */
#include <stdio.h>
#include <stdlib.h>
#include "efs/common.h"
#include "efs/kv_lsm.h"
#include "efs/kv_snap.h"

int main(int argc, char **argv)
{
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_SYNC};
    struct efs_kv *kv = argc == 3 ? efs_kv_lsm_open(argv[1], &cfg) : NULL;
    if (!kv) return 2;
    for (int group = 0; group <= 2; group += 2) {
        uint8_t *data = NULL;
        uint32_t len = 0;
        char path[4096];
        if (efs_kv_group_export(kv, (uint8_t)group, 256u << 20, &data, &len) != EFS_OK) return 3;
        snprintf(path, sizeof(path), "%s.%d", argv[2], group);
        FILE *f = fopen(path, "w");
        if (!f || fwrite(data, 1, len, f) != len || fclose(f)) return 4;
        free(data);
    }
    efs_kv_lsm_close(kv);
    return 0;
}
