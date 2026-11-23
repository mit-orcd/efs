/* K120 driver: a blocking FLOCK (WAIT) whose reply is lost and that the client sends again, on a real three-member
 * cluster. Linked against libefs.a; the transport and the server run unmodified. A lost reply is the same as in
 * scripts/evidence/u4/network_receipts.c: the real RPC runs and its answer is thrown away.
 * tests/test_k120_flock_resend.py drives it with one command per line on stdin; every answer is one line on stdout.
 *   setup                 create a file and open its lease        -> READY <ino> <generation> <EFS_ERR_AGAIN>
 *   hold <owner>          NB exclusive grant, must succeed        -> RC hold <rc>
 *   try <owner>           NB exclusive grant (a second holder?)   -> RC try <rc>
 *   unlock <owner>        release                                 -> RC unlock <rc>
 *   begin <n> <owner>     new blocking request n (EX, whole file) -> RC begin <rc>
 *   submit <n> real|lose  one submit of request n in its own thread (the first send, or a resend). It returns
 *                         when the server answers: SUBMIT <n> <rc> known=<k>; "lose" throws the answer away.
 *   resume <n>            efs_client_wait_resume on the real transport (what the FUSE client does) -> RESUME <n> <rc> complete=<c> result=<r>
 *   cancel <n>            efs_client_wait_cancel                  -> CANCEL <n> <rc> complete=<c> result=<r>
 *   quit                  close the lease and stop                -> BYE */
#include "parse_host_port.h"
#include "client_internal.h"
#include "efs/common.h"
#include "efs/session.h"
#include "efs/kv_key.h"
#include <pthread.h>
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

#define NREQ 4
#ifdef K120_STATELESS
static struct {int active,complete,result;} req[NREQ];
#else
static struct efs_client_wait_request req[NREQ];
#endif
static efs_ino_t ino;
static uint64_t gen;
struct job {int n,lose;uint64_t owner;};
static uint64_t owners[NREQ];
static pthread_mutex_t out_mu=PTHREAD_MUTEX_INITIALIZER;

static void *submit_thread(void *a)
{
    struct job *j=a;int known=0;
#ifdef K120_STATELESS
    /* a tree before the WAIT identities (K114): the blocking FLOCK is the stateless request, a resend is the same call */
    int rc=efs_client_rpc_flock_range(1,ino,EFS_FLOCK_WAIT|EFS_FLOCK_EX,j->owner,0,0,NULL);known=rc==EFS_OK;
#else
    int rc=efs_client_wait_submit_rpc(NULL,&req[j->n],0,&known);
#endif
    pthread_mutex_lock(&out_mu);
    if(j->lose)printf("SUBMIT %d lost\n",j->n);else printf("SUBMIT %d %d known=%d\n",j->n,rc,known);
    pthread_mutex_unlock(&out_mu);
    free(j);return NULL;
}

#ifdef K120_STATELESS
static int mutation(uint32_t op,uint64_t owner){return efs_client_rpc_flock_range(1,ino,op,owner,0,0,NULL);}
#else
static int mutation(uint32_t op,uint64_t owner)
{
    struct efs_client_wait_request r={0};
    assert(!efs_client_wait_begin(&r,1,ino,gen,op,owner,0,UINT64_MAX));
    int rc=efs_client_wait_resume(&r,efs_client_wait_submit_rpc,NULL);
    assert(r.complete&&r.slot==-1);assert(!efs_client_wait_reset(&r));return rc;
}
#endif

int main(int argc,char **argv)
{
    assert(argc==2);setvbuf(stdout,NULL,_IOLBF,0);assert(!client_start(argv[1]));
#ifndef K120_STATELESS
    struct efs_client_lease_request lease={0};
#endif
    char line[128];
    while(fgets(line,sizeof(line),stdin)) {
        char cmd[16]="",mode[8]="";unsigned n=0;unsigned long long owner=0;
        sscanf(line,"%15s",cmd);
        if(!strcmp(cmd,"setup")) {
            struct efs_inode created={0};
            assert(!efs_client_create_result_inode(EFS_ROOT_INO,"k120-flock",S_IFREG|0600,getuid(),getgid(),0,&ino,&created));
            gen=created.generation;assert(ino&&gen);
#ifndef K120_STATELESS
            assert(!efs_client_lease_begin(&lease,ino,gen,EFS_LEASE_EDGE_OPEN,0));
            assert(!efs_client_lease_resume(&lease,0)&&lease.complete);assert(!efs_client_lease_reset(&lease));
#endif
            printf("READY %llu %llu %d\n",(unsigned long long)ino,(unsigned long long)gen,EFS_ERR_AGAIN);
        } else if(!strcmp(cmd,"hold")&&sscanf(line,"%*s %llu",&owner)==1)
            printf("RC hold %d\n",mutation(EFS_FLOCK_NB|EFS_FLOCK_EX,owner));
        else if(!strcmp(cmd,"try")&&sscanf(line,"%*s %llu",&owner)==1)
            printf("RC try %d\n",mutation(EFS_FLOCK_NB|EFS_FLOCK_EX,owner));
        else if(!strcmp(cmd,"unlock")&&sscanf(line,"%*s %llu",&owner)==1)
            printf("RC unlock %d\n",mutation(EFS_FLOCK_UN,owner));
        else if(!strcmp(cmd,"begin")&&sscanf(line,"%*s %u %llu",&n,&owner)==2&&n<NREQ)
{
            owners[n]=owner;
#ifdef K120_STATELESS
            printf("RC begin 0\n");
#else
            printf("RC begin %d\n",efs_client_wait_begin(&req[n],1,ino,gen,EFS_FLOCK_WAIT|EFS_FLOCK_EX,owner,0,UINT64_MAX));
#endif
        }
        else if(!strcmp(cmd,"submit")&&sscanf(line,"%*s %u %7s",&n,mode)==2&&n<NREQ) {
            struct job *j=calloc(1,sizeof(*j));j->n=n;j->lose=!strcmp(mode,"lose");j->owner=owners[n];
            pthread_t t;
            assert(!pthread_create(&t,NULL,submit_thread,j));pthread_detach(t);
        } else if(!strcmp(cmd,"resume")&&sscanf(line,"%*s %u",&n)==1&&n<NREQ) {
#ifndef K120_STATELESS
            int rc=efs_client_wait_resume(&req[n],efs_client_wait_submit_rpc,NULL);
            printf("RESUME %u %d complete=%d result=%d\n",n,rc,req[n].complete,req[n].result);
#endif
        } else if(!strcmp(cmd,"cancel")&&sscanf(line,"%*s %u",&n)==1&&n<NREQ) {
#ifndef K120_STATELESS
            int rc=efs_client_wait_cancel(&req[n],efs_client_wait_submit_rpc,NULL);
            printf("CANCEL %u %d complete=%d result=%d\n",n,rc,req[n].complete,req[n].result);
#endif
        } else if(!strcmp(cmd,"quit"))break;
        else {printf("BAD %s",line);return 2;}
    }
#ifndef K120_STATELESS
    for(unsigned i=0;i<NREQ;i++)if(req[i].active&&req[i].complete)efs_client_wait_reset(&req[i]);
    assert(!efs_client_lease_begin(&lease,ino,gen,EFS_LEASE_EDGE_CLOSE,0));
    assert(!efs_client_lease_resume(&lease,0)&&lease.complete);assert(!efs_client_lease_reset(&lease));
#endif
    efs_client_view_stop();assert(!efs_client_shutdown());
    puts("BYE");return 0;
}
