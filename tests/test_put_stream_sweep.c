/* K140: stream certificates (meta/put-stream/) are removed once the session floor
 * passes their epoch, and a crashed seal's temporaries are swept. Real files, real
 * stripe rwlock, the production sweep. Invariants:
 *  a  a floor raise to F removes the uuid's certificates of epoch < F (every shard),
 *     keeps epoch >= F, keeps other uuids, and keeps the enforced floor of a kept one;
 *  b  after the sweep a replayed seal of an epoch below the floor answers OK and
 *     writes no file; the PUT of that epoch is still refused (session gate);
 *  c  the temporaries of that uuid go with the sweep, those of others stay;
 *  d  startup sweep (crash after the session floor, before the sweep): removes what
 *     a) would have, every uuid's temporaries, and leaves everything when the
 *     session certificate is damaged (fail closed);
 *  e  the floor is acted on only once its directories are synced (a failed sync
 *     keeps the files and is an IO error for a replayed seal);
 *  f  a seal at epoch == floor writes a certificate that is enforced. */
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <unistd.h>
static unsigned sync_calls,fail_sync;static int fail_all;
static int storage_fsync(int fd){sync_calls++;if(fail_all || sync_calls==fail_sync){errno=EIO;return -1;}return fsync(fd);}
#define fsync storage_fsync
#include "../src/server/put_fence.c"
#undef fsync
#include "test_tmpdir.h"
static struct efsd_server server;
static uint8_t U[16]={9,8,7,6},V[16]={1,2,3,4},W[16]={5,5,5,5};
static char root[EFS_TEST_PATH];
static unsigned count(const char *needle)
{
    char dir[EFS_TEST_PATH+32];snprintf(dir,sizeof(dir),"%s/meta/put-stream",root);
    DIR *d=opendir(dir);unsigned n=0;if(!d)return 0;
    for(struct dirent *e;(e=readdir(d));)if(e->d_name[0]!='.' && strstr(e->d_name,needle))n++;
    closedir(d);return n;
}
static void hex(const uint8_t u[16],char out[33]){for(unsigned i=0;i<16;i++)snprintf(out+2*i,3,"%02x",u[i]);}
static void plant_tmp(const uint8_t u[16],uint32_t epoch)
{
    char h[33],p[EFS_TEST_PATH+160];hex(u,h);
    snprintf(p,sizeof(p),"%s/meta/put-stream/%s.%08x.00000000.tmp.abcdef",root,h,epoch);
    int fd=open(p,O_WRONLY|O_CREAT,0644);assert(fd>=0&&write(fd,"x",1)==1&&!close(fd));
}
static int put(const uint8_t u[16],uint32_t ep,uint32_t sh,uint64_t seq)
{
    struct efs_put_storage_guard g={0};int rc=server_put_stream_begin(&server,u,ep,sh,seq,&g);
    if(rc==EFS_OK)server_put_session_end(&g);
    return rc;
}
static void seal_all(const uint8_t u[16],uint32_t lo,uint32_t hi)
{
    for(uint32_t ep=lo;ep<=hi;ep++)for(uint32_t sh=0;sh<2;sh++)assert(!server_put_stream_seal(&server,u,ep,sh,10));
}
int main(void)
{
    char h[33];
    efs_test_path(root,sizeof(root),"efs-put-sweep-XXXXXX");assert(efs_test_mkdtemp(root));
    server.storage_path_count=1;strcpy(server.storage_paths[0],root);
    /* two sessions' worth of streams for U, one for V: 2 shards each. */
    seal_all(U,1,3);seal_all(V,1,1);
    hex(U,h);assert(count(h)==6);hex(V,h);assert(count(h)==2);
    plant_tmp(U,3);plant_tmp(V,1);
    /* a, c: floor 3 passes epochs 1 and 2 of U. */
    assert(!server_put_session_fence(&server,U,3));
    hex(U,h);assert(count(h)==2);          /* epoch 3, both shards: not passed */
    assert(count(".tmp.")==1);              /* U's temporary gone, V's stays */
    hex(V,h);assert(count(h)==3);
    assert(put(U,3,0,10)==EFS_ERR_STALE&&put(U,3,1,11)==EFS_OK); /* kept certificate still enforced */
    /* b: replayed collection of a swept epoch. */
    unsigned before=count("");
    assert(!server_put_stream_seal(&server,U,2,0,50)&&count("")==before);
    assert(put(U,2,0,99)==EFS_ERR_STALE&&put(U,1,1,99)==EFS_ERR_STALE);
    /* a raise that does not pass any epoch removes nothing of epoch 3 (floor == epoch). */
    assert(!server_put_session_fence(&server,U,3)&&count("")==before);
    /* f: epoch == floor is live, not swept and not skipped. */
    assert(!server_put_stream_seal(&server,U,3,0,20)&&put(U,3,0,20)==EFS_ERR_STALE&&put(U,3,0,21)==EFS_OK);
    /* d: crash after the session certificate, before the sweep. */
    seal_all(W,1,2);plant_tmp(W,2);
    uint8_t c[PUT_SESSION_CERT_BYTES]={0};memcpy(c,"EPF1",4);memcpy(c+4,W,16);c[23]=2;efs_hash(c,24,c+24);
    char path[EFS_MAX_PATH+80];pthread_rwlock_t *m;assert(!storage_fence_path(&server,W,path,&m));
    assert(!fence_write(path,c,sizeof(c)));
    hex(W,h);assert(count(h)==5);
    server_put_stream_sweep_all(&server);
    assert(count(h)==2);                    /* epoch 2 kept, epoch 1 and the temporary gone */
    hex(V,h);assert(count(h)==2);          /* V has no session certificate: certificates stay, temporary goes */
    assert(count(".tmp.")==0);
    /* damaged session certificate: nothing of that uuid is removed. */
    plant_tmp(W,2);
    int fd=open(path,O_WRONLY);assert(fd>=0);uint8_t bad=255;assert(pwrite(fd,&bad,1,30)==1&&!close(fd));
    before=count("");server_put_stream_sweep_all(&server);assert(count("")==before);
    /* e: session certificate renamed, parents not yet synced (no cache entry). */
    uint8_t X[16]={7,7,7,7};seal_all(X,1,1);hex(X,h);assert(count(h)==2);
    memset(c,0,sizeof(c));memcpy(c,"EPF1",4);memcpy(c+4,X,16);c[23]=2;efs_hash(c,24,c+24);
    assert(!storage_fence_path(&server,X,path,&m)&&!fence_write(path,c,sizeof(c)));
    fail_all=1;server_put_stream_sweep_all(&server);fail_all=0;assert(count(h)==2);
    fail_sync=sync_calls+1;assert(server_put_stream_seal(&server,X,1,0,50)==EFS_ERR_IO);fail_sync=0;assert(count(h)==2);
    assert(!server_put_stream_seal(&server,X,1,0,50)&&count(h)==2);
    server_put_stream_sweep_all(&server);assert(count(h)==0);
    puts("K140 stream certificate sweep: floor passes epoch, tmp swept, replay writes nothing, startup sweep, fail-closed PASS");
    return 0;
}
