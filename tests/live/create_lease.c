/* CREATE initial lease: lost adoption, cold replay, unlink and last close. */
#include "efs/protocol.h"
#include "efs/network.h"
#include "efs/opid.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/raft.h"
#include "live_session.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
static unsigned port;
static uint64_t owner;
/* K5: the CREATE-time open lease belongs to this session; HOLD names it. */
static void session_uuid(uint8_t uuid[16]){memset(uuid,0,16);memcpy(uuid,&owner,sizeof(owner));uuid[15]=93;}
static struct efs_msg_inode_reply call(unsigned type,const void *request,unsigned size,unsigned seq)
{
    uint8_t packet[sizeof(struct efs_msg_inode_create) + EFS_OPID_WIRE_LEN];
    _Static_assert(sizeof(packet) >= sizeof(struct efs_msg_inode_create) + EFS_OPID_WIRE_LEN,
                   "lease fixture must fit CREATE plus its operation identity");
    assert(size+EFS_OPID_WIRE_LEN<=sizeof(packet));
    memcpy(packet,request,size);
    unsigned length=size;
    if(seq){struct efs_opid_req q={0};session_uuid(q.id.client_uuid);q.id.session_epoch=1;q.id.seq=seq;efs_opid_req_pack(&q,packet+size);length+=EFS_OPID_WIRE_LEN;}
    for(unsigned attempt=0;attempt<400;attempt++){
        int fd=efs_connect_declared("127.0.0.1",port+attempt%4);
        if(fd<0){usleep(10000);continue;}
        efs_set_recv_timeout(fd,5000);efs_set_send_timeout(fd,5000);
        int rc=efs_send_msg(fd,type,packet,length);
        void *body=NULL;unsigned len=0;uint8_t reply_type=0;
        if(!rc)rc=efs_recv_msg(fd,&reply_type,&body,&len);
        close(fd);
        if(rc){free(body);usleep(10000);continue;}
        assert(reply_type==type+1 && len==sizeof(struct efs_msg_inode_reply));
        struct efs_msg_inode_reply reply;memcpy(&reply,body,sizeof(reply));free(body);
        if(reply.status==EFS_INODE_RPC_BUSY || reply.status==EFS_INODE_RPC_NOT_PRIMARY){usleep(10000);continue;}
        return reply;
    }
    abort();
}
int main(int argc,char **argv)
{
    efs_declare_admin();
    assert(argc==5);port=atoi(argv[1]);efs_ino_t parent=strtoull(argv[2],NULL,10);
    owner=strtoull(argv[3],NULL,10);efs_ino_t expected=strtoull(argv[4],NULL,10);
    assert(parent && owner);
    {uint8_t uuid[16];session_uuid(uuid);live_session_create(port,uuid,1);}
    struct efs_msg_inode_create create={0};create.export_id=1;create.parent=parent;
    create.mode=S_IFREG|0600;create.flags=EFS_CREATE_F_HOLD;create.owner=owner;
    unsigned shard=0;
    for(unsigned i=0;i<10000;i++){
        snprintf(create.name,sizeof(create.name),"lease-%u",i);
        shard=efs_kv_dentry_shard(parent,create.name,EFS_META_LAYOUT_HASHED);
        if(efs_raft_shard_group(shard)!=efs_raft_shard_group(efs_kv_inode_shard(parent)))break;
    }
    assert(efs_raft_shard_group(shard)!=efs_raft_shard_group(efs_kv_inode_shard(parent)));
    struct efs_msg_inode_reply reply=call(EFS_MSG_INODE_CREATE,&create,sizeof(create),1);
    assert(reply.status==EFS_INODE_RPC_OK && reply.inode.ino);
    efs_ino_t ino=reply.inode.ino;
    if(!expected){printf("%llu %s %u\n",(unsigned long long)ino,create.name,shard);return 0;}
    assert(ino==expected);
    struct efs_msg_inode_unlink unlink={0};unlink.export_id=1;unlink.parent=parent;
    strcpy(unlink.name,create.name);
    {   /* K126: the victim as the server shows it now (a replayed CREATE reply carries no revision) */
        struct efs_msg_inode_getattr ga={0};ga.export_id=1;ga.ino=ino;
        struct efs_msg_inode_reply cur=call(EFS_MSG_INODE_GETATTR,&ga,sizeof(ga),0);assert(cur.status==EFS_INODE_RPC_OK);
        unlink.victim=(struct efs_victim){.ino=ino,.generation=cur.inode.generation,.revision=cur.inode.revision,.size=cur.inode.size,.nlink=cur.inode.nlink};
    }
    reply=call(EFS_MSG_INODE_UNLINK,&unlink,sizeof(unlink),2);assert(reply.status==EFS_INODE_RPC_OK);
    struct efs_msg_inode_getattr getattr={0};getattr.export_id=1;getattr.ino=ino;
    reply=call(EFS_MSG_INODE_GETATTR,&getattr,sizeof(getattr),0);
    assert(reply.status==EFS_INODE_RPC_OK && reply.inode.ino==ino && reply.inode.nlink==0);
    struct efs_msg_inode_hold close={0};close.export_id=1;close.ino=ino;close.owner=owner;
    reply=call(EFS_MSG_INODE_HOLD,&close,sizeof(close),3);assert(reply.status==EFS_INODE_RPC_OK);
    for(unsigned i=0;i<1000;i++){
        reply=call(EFS_MSG_INODE_GETATTR,&getattr,sizeof(getattr),0);
        if(reply.status==EFS_INODE_RPC_NOT_FOUND){puts("cold CREATE replay/open-unlinked/last-close PASS");return 0;}
        assert(reply.status==EFS_INODE_RPC_OK);usleep(10000);
    }
    abort();
}
