#include "efs/protocol.h"
#include <assert.h>

int main(void)
{
    uint8_t data[] = { EFS_MODE_REFUSED_CODE, EFS_MSG_BENCH_PUT };
    assert(efs_mode_refusal_decode(EFS_MSG_MODE_REFUSED, data, sizeof(data),
                                   EFS_MSG_BENCH_PUT) == EFS_ERR_METADATA_ONLY);
    assert(efs_mode_refusal_decode(EFS_MSG_BENCH_PUT_REPLY, data, sizeof(data),
                                   EFS_MSG_BENCH_PUT) == EFS_OK);
    assert(efs_mode_refusal_decode(EFS_MSG_MODE_REFUSED, data, sizeof(data),
                                   EFS_MSG_PUT_CHUNK) == EFS_ERR_PROTO);
    assert(efs_mode_refusal_decode(EFS_MSG_MODE_REFUSED, data, 1,
                                   EFS_MSG_BENCH_PUT) == EFS_ERR_PROTO);
    data[0] = 0;
    assert(efs_mode_refusal_decode(EFS_MSG_MODE_REFUSED, data, sizeof(data),
                                   EFS_MSG_BENCH_PUT) == EFS_ERR_PROTO);
}
