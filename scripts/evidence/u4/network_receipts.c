/* U4 actual TCP receipts with controlled loss at the caller proof boundary.
 * The transport runs unmodified. This is not a packet-loss or cut-hook test. */
#include "parse_host_port.h"
#include "client_internal.h"
#include "efs/common.h"
#include "efs/session.h"
#include "efs/kv_key.h"
#include <sys/stat.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static int client_start(const char *seed)
{
    char host[64]; uint16_t port;
    if (efs_parse_host_port(seed, host, sizeof(host), &port)) return EFS_ERR_INVAL;
    const char *nodes[EFS_MAX_NODES] = {seed};
    memset(&g_client, 0, sizeof(g_client));
    pthread_mutex_init(&g_client.lock, NULL);
    efs_client_init_nodes(&g_client, nodes, 1);
    snprintf(g_client.export_name, sizeof(g_client.export_name), "%s", "default");
    g_client.export_id = 1;
    efs_export_init(&g_client.export, 1, "default");
    g_client.export.root.shard_bits = EFS_KV_SHARD_BITS;
    g_client.export.root.shard_count = 1u << EFS_KV_SHARD_BITS;
    g_client.export.chunk_size = EFS_DEFAULT_CHUNK_SIZE;
    efs_client_setup_mount_token();
    int rc = efs_client_discover_nodes(&g_client, host, port);
    if (rc == EFS_OK) rc = efs_client_view_mount();
    if (rc == EFS_OK) rc = efs_client_session_start();
    if (rc != EFS_OK) return rc;
    efs_dcache_init();
    efs_client_enable_meta_batch(4096);
    return efs_client_view_start();
}

static int lose_proof(void *ctx,const struct efs_client_wait_request *r,int cancel,int *known){int rc=efs_client_wait_submit_rpc(ctx,r,cancel,known);assert(!rc&&*known==1);*known=0;return EFS_ERR_NET;}
static int unseen(void *ctx,const struct efs_client_wait_request *r,int cancel,int *known){(void)ctx;(void)r;assert(!cancel);*known=0;return EFS_ERR_NET;}
static void begin(struct efs_client_wait_request *r,efs_ino_t ino,uint64_t generation,uint32_t op,uint64_t owner){assert(!efs_client_wait_begin(r,1,ino,generation,op,owner,0,UINT64_MAX));}
static int mutation(efs_ino_t ino,uint64_t gen,uint32_t op,uint64_t owner){struct efs_client_wait_request r={0};begin(&r,ino,gen,op,owner);int rc=efs_client_wait_resume(&r,efs_client_wait_submit_rpc,NULL);assert(r.complete&&r.slot==-1);assert(!efs_client_wait_reset(&r));return rc;}
int main(int argc,char **argv){assert(argc==2);setvbuf(stdout,NULL,_IONBF,0);assert(!client_start(argv[1]));
 efs_ino_t ino=0;struct efs_inode created={0};assert(!efs_client_create_result_inode(EFS_ROOT_INO,"u4-network-proof",S_IFREG|0600,getuid(),getgid(),0,&ino,&created));assert(ino&&created.generation);
 struct efs_client_lease_request lease={0};assert(!efs_client_lease_begin(&lease,ino,created.generation,EFS_LEASE_EDGE_OPEN,0));assert(!efs_client_lease_resume(&lease,0)&&lease.complete);assert(!efs_client_lease_reset(&lease));
 struct efs_client_wait_request grant={0};begin(&grant,ino,created.generation,EFS_FLOCK_WAIT|EFS_FLOCK_EX,500);int slot=grant.slot;
 assert(efs_client_wait_resume(&grant,lose_proof,NULL)==EFS_ERR_NET&&!grant.complete&&grant.slot==slot);
 assert(mutation(ino,created.generation,EFS_FLOCK_NB|EFS_FLOCK_EX,501)==EFS_ERR_AGAIN);
 /* Preserve the low request through an actual clean stop/restart of all
  * three private daemon stores, arranged by the Python controller. */
 puts("RESTART");char line[32];assert(fgets(line,sizeof(line),stdin)&&!strcmp(line,"CONTINUE\n"));
 assert(!efs_client_wait_cancel(&grant,efs_client_wait_submit_rpc,NULL)&&grant.complete&&grant.result==EFS_OK&&grant.slot==-1);assert(!efs_client_wait_reset(&grant));
 struct efs_client_wait_request un={0};begin(&un,ino,created.generation,EFS_FLOCK_UN,500);assert(efs_client_wait_resume(&un,lose_proof,NULL)==EFS_ERR_NET&&!un.complete);
 assert(efs_client_wait_cancel(&un,efs_client_wait_submit_rpc,NULL)==EFS_ERR_INVAL&&!un.complete);
 assert(!mutation(ino,created.generation,EFS_FLOCK_EX|EFS_FLOCK_NB,500));
 assert(!efs_client_wait_resume(&un,efs_client_wait_submit_rpc,NULL)&&un.complete);assert(!efs_client_wait_reset(&un));
 assert(mutation(ino,created.generation,EFS_FLOCK_EX|EFS_FLOCK_NB,501)==EFS_ERR_AGAIN);
 struct efs_client_wait_request cancel={0};begin(&cancel,ino,created.generation,EFS_FLOCK_WAIT|EFS_FLOCK_EX,501);assert(efs_client_wait_resume(&cancel,unseen,NULL)==EFS_ERR_NET&&!cancel.complete);assert(efs_client_wait_cancel(&cancel,efs_client_wait_submit_rpc,NULL)==EFS_ERR_AGAIN&&cancel.complete);
 int known=0;assert(efs_client_wait_submit_rpc(NULL,&cancel,0,&known)==EFS_ERR_AGAIN&&known==1);assert(!efs_client_wait_reset(&cancel));
 assert(!mutation(ino,created.generation,EFS_FLOCK_UN,500));assert(!mutation(ino,created.generation,EFS_FLOCK_EX|EFS_FLOCK_NB,501));assert(!mutation(ino,created.generation,EFS_FLOCK_UN,501));
 assert(!efs_client_lease_begin(&lease,ino,created.generation,EFS_LEASE_EDGE_CLOSE,0));assert(!efs_client_lease_resume(&lease,0)&&lease.complete);assert(!efs_client_lease_reset(&lease));efs_client_view_stop();assert(!efs_client_shutdown());puts("PASS: actual TCP terminal receipts survive clean replica restart, grant/cancel order, later grant and delayed unlock replay");return 0;}
