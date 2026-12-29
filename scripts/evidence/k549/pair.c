/* pair KVDIR: adds two level 1 segments over one key range to a stopped member's store. Build against any tree
 * whose libefs.a is built: cc -Iinclude -Isrc/common -Ideps/blake3 -I<this tree>/tests <this file> libefs.a -lpthread */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "../src/kv/kv_lsm_internal.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define EFS_TEST_PATH 4096
#include "k549_pair.h"
int main(int argc, char **argv)
{
    assert(argc == 2); /* older 0..599, newer 300..899, as test_k549_pair_merge's "pair DIR" */
    segment(argv[1], 9000001, 0, 600, 'o');
    segment(argv[1], 9000002, 300, 600, 'N');
    list_pair(argv[1], 0);
    return 0;
}
