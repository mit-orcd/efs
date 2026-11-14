/* K133: per-stream sequence floor on a storage member (put_fence.c): real
 * certificates on disk, real stripe mutex. Invariants:
 *  a  after a seal at s, a PUT of that stream with seq <= s is refused, also from a
 *     process that never saw the seal (a restart reads the file);
 *  b  seq > s is accepted;
 *  c  the floor only moves up; an equal or lower seal is a no-op answered OK;
 *  e  a PUT and a seal racing under the one lock: either the PUT finished first
 *     (its body is there for the collector to delete) or it is refused;
 *  other streams (uuid, epoch, lane shard) keep their own floor;
 *  fail-closed: a failed sync never answers OK, a corrupt certificate refuses. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <unistd.h>
static unsigned sync_calls, fail_sync;
static int storage_fsync(int fd){sync_calls++;if(sync_calls==fail_sync){errno=EIO;return -1;}return fsync(fd);}
#define fsync storage_fsync
#include "../src/server/put_fence.c"
#include "test_tmpdir.h"
#undef fsync
static struct efsd_server server;
static uint8_t uuid[16]={9,8,7,6};
#define EP 3u
#define SH 17u
static int put(struct efsd_server *s,uint64_t seq)
{
    struct efs_put_storage_guard g={0};
    int rc=server_put_stream_begin(s,uuid,EP,SH,seq,&g);
    if(rc==EFS_OK)server_put_session_end(&g);
    else assert(!g.locked);
    return rc;
}
static uint64_t floor_of(struct efsd_server *s)
{
    uint64_t f=99;assert(!server_put_stream_floor(s,uuid,EP,SH,&f));return f;
}
/* e: a body store under the guard, and the collector's seal then delete. */
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static int sealing,sealed,body;
static void *collector(void *unused)
{
    (void)unused;
    pthread_mutex_lock(&mu);sealing=1;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&mu);
    assert(!server_put_stream_seal(&server,uuid,EP,SH,40));
    pthread_mutex_lock(&mu);sealed=1;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&mu);
    body=0; /* the delete, after the seal */
    return NULL;
}
int main(int argc,char **argv)
{
    if(argc==3){ /* a process that never cached a floor: seal argv[2] on the store argv[1] */
        server.storage_path_count=1;strcpy(server.storage_paths[0],argv[1]);
        return server_put_stream_seal(&server,uuid,EP,SH,strtoull(argv[2],NULL,10))?1:0;
    }
    char root[EFS_TEST_PATH];efs_test_path(root,sizeof(root),"efs-put-seqfloor-XXXXXX");assert(efs_test_mkdtemp(root));
    server.storage_path_count=1;strcpy(server.storage_paths[0],root);
    struct efs_put_storage_guard g={0};
    assert(floor_of(&server)==0&&put(&server,1)==EFS_OK);
    assert(server_put_stream_begin(&server,uuid,0,SH,1,&g)==EFS_ERR_INVAL);
    assert(server_put_stream_seal(&server,uuid,EP,SH,0)==EFS_ERR_INVAL);
    /* a, b: the boundary is exact. */
    unsigned before=sync_calls;
    assert(!server_put_stream_seal(&server,uuid,EP,SH,10));
    assert(sync_calls>=before+2); /* certificate file and a directory, before OK */
    assert(floor_of(&server)==10);
    assert(put(&server,10)==EFS_ERR_STALE&&put(&server,9)==EFS_ERR_STALE&&put(&server,1)==EFS_ERR_STALE);
    assert(put(&server,11)==EFS_OK&&put(&server,1000)==EFS_OK);
    /* a: durable: a server struct that shares only the directory still refuses. */
    struct efsd_server cold={.storage_path_count=1};strcpy(cold.storage_paths[0],root);
    assert(put(&cold,10)==EFS_ERR_STALE&&put(&cold,11)==EFS_OK);
    /* c: never down; equal or lower is a no-op that needs no further sync. */
    before=sync_calls;
    assert(!server_put_stream_seal(&server,uuid,EP,SH,10)&&!server_put_stream_seal(&server,uuid,EP,SH,7));
    assert(sync_calls==before&&floor_of(&server)==10&&put(&server,10)==EFS_ERR_STALE);
    /* a lower seal from a process that has not cached the floor must not lower it either. */
    assert(!server_put_stream_seal(&cold,uuid,EP,SH,4)&&floor_of(&server)==10);
    {char cmd[2*EFS_TEST_PATH+64];snprintf(cmd,sizeof(cmd),"%s %s 4",argv[0],root);assert(system(cmd)==0&&floor_of(&server)==10);} /* after a restart too */
    assert(!server_put_stream_seal(&server,uuid,EP,SH,12)&&floor_of(&server)==12&&put(&server,12)==EFS_ERR_STALE);
    /* The stream is (uuid, epoch, lane shard): nothing else is refused. */
    uint8_t other[16]={1};struct efs_put_storage_guard og={0};
    assert(!server_put_stream_begin(&server,other,EP,SH,5,&og));server_put_session_end(&og);
    assert(!server_put_stream_begin(&server,uuid,EP+1,SH,5,&og));server_put_session_end(&og);
    assert(!server_put_stream_begin(&server,uuid,EP,SH+1,5,&og));server_put_session_end(&og);
    /* Durable before OK: a fresh seal syncs the directory, the certificate file and
     * the three parent directories; a failure at any one of those points is an IO
     * error and leaves the old floor, and the repeat then succeeds. */
    uint64_t want=12;
    for(unsigned n=1;n<=5;n++){
        want+=10;fail_sync=sync_calls+n;
        assert(server_put_stream_seal(&server,uuid,EP,SH,want)==EFS_ERR_IO);fail_sync=0;
        if(n<=2)assert(floor_of(&server)==want-10); /* later, the rename already happened */
        unsigned again=sync_calls;
        assert(!server_put_stream_seal(&server,uuid,EP,SH,want)&&floor_of(&server)==want);
        if(n>=3)assert(sync_calls-again>=3); /* renamed but its directories not synced: the repeat syncs them before OK */
    }
    before=sync_calls;assert(!server_put_stream_seal(&server,uuid,EP,SH,want+1));
    assert(sync_calls-before>=5&&floor_of(&server)==want+1);
    /* A corrupt certificate refuses (fail closed) and is not replaced by a lower floor. */
    char path[EFS_MAX_PATH+80];pthread_mutex_t *m;
    assert(!stream_floor_path(&server,uuid,EP,SH,path,&m));
    int fd=open(path,O_WRONLY);assert(fd>=0);uint8_t bad=255;assert(pwrite(fd,&bad,1,30)==1&&!close(fd));
    assert(put(&server,1000)==EFS_ERR_IO&&server_put_stream_seal(&server,uuid,EP,SH,30)==EFS_ERR_IO);
    assert(!unlink(path));
    /* e, order 1: the PUT is in flight; the seal waits for it, then the delete finds its body. */
    pthread_t th;
    assert(!server_put_stream_begin(&server,uuid,EP,SH,35,&g)); /* seq 35 > no floor now */
    body=1;
    assert(!pthread_create(&th,NULL,collector,NULL));
    pthread_mutex_lock(&mu);while(!sealing)pthread_cond_wait(&cv,&mu);assert(!sealed);pthread_mutex_unlock(&mu);
    server_put_session_end(&g);assert(!pthread_join(th,NULL));
    assert(sealed&&body==0&&put(&server,35)==EFS_ERR_STALE&&put(&server,40)==EFS_ERR_STALE);
    /* e, order 2: the seal came first; the PUT is refused and no body appears. */
    assert(put(&server,36)==EFS_ERR_STALE);
    body=0;if(put(&server,36)==EFS_OK)body=1;assert(body==0);
    assert(put(&server,41)==EFS_OK);
    /* The stream floor leaves the session certificate alone: the session gate (a
     * dead client's fence, kept for the D31 drain) still refuses a seq above the floor. */
    assert(!server_put_session_fence(&server,uuid,EP+1)&&put(&server,500)==EFS_ERR_STALE);
    struct efs_put_storage_guard sg={0};assert(server_put_session_begin(&server,uuid,EP,&sg)==EFS_ERR_STALE);
    assert(!server_put_stream_begin(&server,uuid,EP+1,SH,5,&og));server_put_session_end(&og);
    puts("K133 stream sequence floor: exact boundary, restart-durable, monotonic, per-stream, fail-closed, PUT/seal race under the one lock PASS");
    return 0;
}
