/* One real, declared TCP request. Never retries or follows a hint. */
#include "efs/protocol.h"
#include "efs/network.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
int main(int argc,char **argv)
{
    efs_declare_admin();
    assert(argc==3);
    int fd=efs_connect_declared("127.0.0.1",(uint16_t)atoi(argv[1]));
    assert(fd>=0);
    assert(!efs_set_recv_timeout(fd,30000));
    assert(!efs_set_send_timeout(fd,30000));
    int proof=!strcmp(argv[2],"admitted");
    if(proof) {
        uint8_t group=0;
        assert(!efs_send_msg(fd,EFS_MSG_RAFT_MKFS,&group,1));
    } else {
        struct efs_msg_query_snapshot q={.version=EFS_QUERY_VERSION,
            .operation=EFS_QUERY_STATS,.root=1,.max_output=4096,.visit_budget=1};
        assert(!efs_send_msg(fd,EFS_MSG_QUERY_SNAPSHOT,&q,sizeof(q)));
    }
    uint8_t type;void *payload=NULL;uint32_t len=0;
    int rc=efs_recv_msg(fd,&type,&payload,&len);
    if(rc) {printf("connection ended rc=%d\n",rc);close(fd);return 2;}
    if(proof) {
        assert(type==EFS_MSG_RAFT_MKFS_REPLY && len==sizeof(struct efs_msg_raft_mkfs_reply));
        struct efs_msg_raft_mkfs_reply *r=payload;
        /* A coherent proof copy captured before the hold may still succeed;
         * shutdown is a lifetime boundary, not retroactive invalidation. */
        assert(r->rc==EFS_OK || r->rc==EFS_ERR_NOT_PRIMARY || r->rc==EFS_ERR_BUSY);
        assert(r->rc==EFS_OK ? r->index>0 : r->index==0);
        printf("one proof reply rc=%d index=%llu\n",r->rc,(unsigned long long)r->index);
    } else {
        assert(type==EFS_MSG_QUERY_SNAPSHOT_REPLY && len>=sizeof(struct efs_msg_query_snapshot_reply));
        struct efs_msg_query_snapshot_reply *r=payload;
        assert(r->status!=EFS_OK && !r->text_len);
        printf("one query reply status=%d\n",r->status);
    }
    free(payload);
    /* The stopping handler closes instead of accepting another request. */
    char byte;
    assert(recv(fd,&byte,1,0)==0);
    close(fd);
    return 0;
}
