/* D173. Feed the release and standalone declarations to the production gate. */
#include "efs/protocol.h"
#include <stdio.h>

int main(void)
{
    struct efs_msg_client_hello hello = { .magic = {'E','F','S','P'}, .version = 27 };
    int rc = efs_client_hello_check(&hello, sizeof(hello));
    if (rc != EFS_ERR_PROTO) {
        fprintf(stderr, "D173: release declaration 27 returned %d, expected EFS_ERR_PROTO\n", rc);
        return 1;
    }
    for (hello.version = 28; hello.version < 32; ++hello.version) {
        if (efs_client_hello_check(&hello, sizeof(hello)) != EFS_ERR_PROTO) {
            fprintf(stderr, "D173: unexpected acceptance of protocol %u\n", hello.version);
            return 1;
        }
    }
    hello.version = 32;
    if (efs_client_hello_check(&hello, sizeof(hello)) != EFS_OK) {
        fputs("D173: standalone declaration 32 refused\n", stderr);
        return 1;
    }
    puts("PASS D173 protocol 32");
    return 0;
}
