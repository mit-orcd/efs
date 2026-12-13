/* K363: a fragment checksum is 8 bytes in the chunk row, the delta record, the
 * ticket, the wire and the fragment record, and a flipped payload bit is still
 * refused. Uses only names an older tree has too, so it fails there. */
#include "../src/meta/meta_apply/apply_internal.h"
#include "efs/frag_record.h"
#include "efs/put_ticket.h"
#include "efs/protocol.h"
#include <stdio.h>
#include <string.h>

static int failures;
#define SIZE(what, want) do { if ((size_t)(what) != (size_t)(want)) { failures++; \
    printf("FAIL " #what " = %zu, want %zu\n", (size_t)(what), (size_t)(want)); } } while (0)

int main(void)
{
    SIZE(sizeof(((struct efs_chunk_entry *)0)->checksums[0]), 8);
    SIZE(CHUNK_VAL, 108);
    SIZE(DELTA_REC, 68);
    SIZE(EFS_PUT_TICKET_WIRE_LEN, 152);
    SIZE(EFS_PUT_TICKET_VAL_LEN, 124);
    SIZE(EFS_SEGMENT_PUT_HEADER, 32);
    SIZE(EFS_SEGMENT_GET_REPLY, 16);
    SIZE(EFS_GC_FRAG_ITEM_BYTES, 32);
    SIZE(EFS_PUB_STAGE_LEN, 174);

    /* The fragment record stores 8 bytes of the payload's BLAKE3 at 56 and
     * zeros behind them. */
    uint8_t payload[4096], digest[32], rec[EFS_FRAG_RECORD_BYTES], zero[24] = {0};
    memset(payload, 0x5a, sizeof(payload));
    efs_hash(payload, sizeof(payload), digest);
    struct efs_frag_ident id = {.kind = EFS_FRAG_KIND_CHUNK, .space = 1, .payload_len = sizeof(payload),
        .coding_profile = EFS_FRAG_PROFILE_K2F1, .object = 7, .generation = 9};
    if (efs_frag_record_encode(&id, digest, rec) != EFS_OK)
        return 1;
    if (memcmp(rec + 56, digest, 8) || memcmp(rec + 64, zero, sizeof(zero))) {
        failures++;
        printf("FAIL fragment record holds more than 8 sum bytes\n");
    }
    /* Read and scrub both decide with efs_frag_verify: every single flipped
     * bit of the payload is refused. */
    if (efs_frag_verify(payload, sizeof(payload), rec, sizeof(rec), &id, NULL, NULL) != EFS_OK)
        return 1;
    for (unsigned bit = 0; bit < 8 * sizeof(payload); bit++) {
        payload[bit / 8] ^= (uint8_t)(1u << (bit % 8));
        if (efs_frag_verify(payload, sizeof(payload), rec, sizeof(rec), &id, NULL, NULL) != EFS_ERR_CHECKSUM) {
            failures++;
            printf("FAIL flipped payload bit %u was not refused\n", bit);
            break;
        }
        payload[bit / 8] ^= (uint8_t)(1u << (bit % 8));
    }
    if (failures)
        return 1;
    puts("fragment sums: 8-byte sizes, record layout and 32768 flipped bits PASS");
    return 0;
}
