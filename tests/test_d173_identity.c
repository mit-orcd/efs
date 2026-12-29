/* D173: check the real identity codec before opening the member store. */
#include "../src/server/member_store.h"
#include "efs/common.h"
#include "efs/checksum.h"
#include "efs/byteorder.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void)
{
    uint8_t encoded[EFS_IDENTITY_FILE_LEN];
    struct member_store seed = {
        .state = EFS_MEMBER_SEED, .member_id = 1, .token = 8,
        .cluster = 9, .addr = "127.0.0.1", .port = 18600
    };
    struct member_store decoded = {0};
    char error[512];

    assert(member_store_identity_encode(&seed, encoded) == EFS_OK);
    uint32_t version = efs_load_be32(encoded + 8);
    if (version != 18) {
        fprintf(stderr, "D173: expected identity version 18, got %u\n", version);
        return 1;
    }
    efs_store_be32(encoded + 8, 16);
    efs_hash(encoded, sizeof(encoded) - 32, encoded + sizeof(encoded) - 32);
    assert(member_store_identity_decode(encoded, sizeof(encoded), &decoded, error, sizeof(error))
           == EFS_ERR_UNSUPPORTED);
    assert(strstr(error, "another version (16, this build reads 18)"));
    return 0;
}
