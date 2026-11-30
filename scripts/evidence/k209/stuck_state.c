/* K209: for every publication stage and mark left in a stopped member's KV (a scratch copy), print the owner's
 * decision, the staged publication, what the chunk row holds and the ticket's state. */
#include <stdio.h>
#include <string.h>
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/meta_apply.h"
#include "efs/put_ticket.h"
#include "efs/txn.h"

static struct efs_kv *kv;
static uint64_t be(const uint8_t *p, int n) { uint64_t v = 0; for (int i = 0; i < n; i++) v = v << 8 | p[i]; return v; }

static int cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    struct efs_txid t;
    struct efs_txn_parts parts;
    uint32_t used = 0, shard = (uint32_t)be(k, 2), coord;
    int dec = -1, rc;
    (void)u;
    if (efs_txn_record_head_parse(v, vl, &t, &parts, &used) != EFS_OK) { printf("unparsed shard %u\n", shard); return 0; }
    coord = efs_txn_coordinator(&t, &parts);
    rc = efs_txn_decision_get(kv, coord, &t, &dec);
    printf("%s shard=%u ino=%llu tx=", kl == 24 ? "stage" : "mark", shard, (unsigned long long)be(k + 3, 8));
    for (int i = 0; i < 16; i++) printf("%02x", t.bytes[i]);
    printf(" coord=%u decision rc=%d dec=%d", coord, rc, dec);
    if (kl == 24) {
        struct efs_meta_pub p;
        struct efs_meta_chunk ch;
        struct efs_meta_row row;
        struct efs_put_ticket tk;
        uint32_t state = 0, ci;
        if (efs_meta_pub_stage_decode(v + used, vl - used, &p, NULL) != EFS_OK) { printf(" bad stage\n"); return 0; }
        ci = p.chunk_index;
        memset(&ch, 0, sizeof(ch));
        int crc = efs_meta_apply_get_chunk(kv, p.ino, ci, &ch);
        memset(&row, 0, sizeof(row));
        int irc = efs_meta_apply_get_inode(kv, p.ino, &row);
        int trc = efs_put_ticket_from_pub(&p, &tk);
        if (trc == EFS_OK) trc = efs_put_ticket_state(kv, &tk, &state);
        printf("\n    ci=%u lane_local=%d epoch=%llu expected=%llu candidate=%llu span=%u uncond=%d | chunk rc=%d gen=%llu epoch=%llu"
               " -> %s | row rc=%d epoch=%llu | ticket rc=%d state=%u (published=%d)", ci, (int)p.lane_local,
               (unsigned long long)p.content_epoch, (unsigned long long)p.expected_gen,
               (unsigned long long)p.candidate_gen, (unsigned)p.delta_len, (int)p.unconditional, crc,
               (unsigned long long)ch.generation, (unsigned long long)ch.content_epoch,
               ch.generation == p.candidate_gen ? "ROW HOLDS THE STAGED OBJECT" : "row differs", irc,
               (unsigned long long)row.content_epoch, trc, state, EFS_PUT_TICKET_PUBLISHED);
    } else {
        printf(" mark");
    }
    printf("\n");
    return 0;
}

int main(int argc, char **argv)
{
    kv = efs_kv_lsm_open(argc > 1 ? argv[1] : "", NULL);
    if (!kv) { fprintf(stderr, "open failed\n"); return 1; }
    for (uint32_t s = 0; s < 4096; s++) {
        uint8_t pref[3] = {(uint8_t)(s >> 8), (uint8_t)s, EFS_KV_KIND_PUB_STAGE};
        efs_kv_scan_prefix(kv, pref, 3, cb, NULL);
    }
    efs_kv_lsm_close(kv);
    return 0;
}
