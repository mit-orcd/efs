#include "efs/protocol.h"
#include <assert.h>

int main(void)
{
    struct efs_msg_hello hello = { .mode = 1 };
    struct efs_msg_hello_ack ack = { .mode = 1 };

    assert(efs_hello_mode_matches(1, hello.mode));
    assert(efs_hello_mode_matches(1, ack.mode));
    assert(!efs_hello_mode_matches(0, hello.mode));
    assert(!efs_hello_mode_matches(1, 0));
    assert(!efs_hello_mode_matches(2, 2));
}
