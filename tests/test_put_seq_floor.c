/* K133: per-stream sequence floor on a storage member (put_fence.c): real
 * certificates on disk, real stripe rwlock. Invariants:
 *  a  after a seal at s, a PUT of that stream with seq <= s is refused, also from a
 *     process that never saw the seal (a restart reads the file);
 *  b  seq > s is accepted;
 *  c  the floor only moves up; an equal or lower seal is a no-op answered OK;
 *  d  distinct slots can overlap within a stream, while a retry waits for its slot;
 *  e  a PUT and a seal racing: either the PUT finished first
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
/* Observe real contention before letting the first PUT go. The worker also
 * signals on completion, so accidentally skipping the lock fails the test. */
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static int blocked,finished;
static _Thread_local pthread_mutex_t *watch_slot;
static _Thread_local pthread_rwlock_t *watch_seal;
static void announce(int *flag)
{
    pthread_mutex_lock(&mu);
    *flag=1;
    pthread_cond_broadcast(&cv);
    pthread_mutex_unlock(&mu);
}
static int observe_slot(pthread_mutex_t *m)
{
    if(m==watch_slot) {
        assert(pthread_mutex_trylock(m)==EBUSY);
        announce(&blocked);
    }
    return pthread_mutex_lock(m);
}
static int observe_seal(pthread_rwlock_t *m)
{
    if(m==watch_seal) {
        assert(pthread_rwlock_trywrlock(m)==EBUSY);
        announce(&blocked);
    }
    return pthread_rwlock_wrlock(m);
}
#define pthread_mutex_lock observe_slot
#define pthread_rwlock_wrlock observe_seal
#define fsync storage_fsync
#include "../src/server/put_fence.c"
#undef fsync
#undef pthread_rwlock_wrlock
#undef pthread_mutex_lock
#include "test_tmpdir.h"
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
enum contender { OTHER_SLOT, RETRY, STREAM_SEAL, SESSION_SEAL };
struct race {
    enum contender op;
    struct efs_put_ticket ticket;
    struct efs_put_storage_guard held;
    int body;
};
static void *contend(void *arg)
{
    struct race *r=arg;
    if(r->op==OTHER_SLOT || r->op==RETRY) {
        struct efs_put_ticket t=r->ticket;
        if(r->op==RETRY)watch_slot=r->held.slot;
        else {
            /* Keep the same lane shard, choose another lock stripe. */
            t.id.seq++;
            t.object++;
            do {
                t.ci+=EFS_META_LANES;
                assert(t.ci<=1024*EFS_META_LANES);
            } while(put_slot_lock(&t,0)==r->held.slot);
        }
        struct efs_put_storage_guard g={0};
        assert(!server_put_fragment_begin(&server,&t,0,&g));
        if(r->op==RETRY)assert(r->body==1);
        server_put_session_end(&g);
    } else {
        watch_seal=r->held.locked;
        if(r->op==STREAM_SEAL)assert(!server_put_stream_seal(&server,uuid,EP,SH,40));
        else assert(!server_put_session_fence(&server,uuid,EP+1));
        assert(r->body==1);
        r->body=0; /* collector deletes the body after sealing */
    }
    announce(&finished);
    return NULL;
}
static void race_put(enum contender op)
{
    struct race r={.op=op,.ticket={.ino=4096+SH,.object=7}};
    memcpy(r.ticket.id.client_uuid,uuid,sizeof(uuid));
    r.ticket.id.session_epoch=EP;
    r.ticket.id.seq=op==SESSION_SEAL?41:35;
    assert(efs_kv_lane_shard(r.ticket.ino,0)==SH);
    assert(!server_put_fragment_begin(&server,&r.ticket,0,&r.held));
    assert(r.held.slot && r.held.locked);
    blocked=finished=0;
    pthread_t th;
    assert(!pthread_create(&th,NULL,contend,&r));
    pthread_mutex_lock(&mu);
    while(!blocked && !finished)pthread_cond_wait(&cv,&mu);
    if(op==OTHER_SLOT)assert(finished && !blocked);
    else assert(blocked && !finished);
    pthread_mutex_unlock(&mu);
    r.body=1;
    server_put_session_end(&r.held);
    assert(!pthread_join(th,NULL) && finished);
    assert(!r.held.slot && !r.held.locked);
    if(op==STREAM_SEAL || op==SESSION_SEAL) {
        assert(!r.body);
        assert(server_put_fragment_begin(&server,&r.ticket,0,&r.held)==EFS_ERR_STALE);
        assert(!r.held.slot && !r.held.locked);
        pthread_mutex_t *slot=put_slot_lock(&r.ticket,0);
        assert(!pthread_mutex_trylock(slot));
        pthread_mutex_unlock(slot);
    }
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
    char path[EFS_MAX_PATH+80];pthread_rwlock_t *m;
    assert(!stream_floor_path(&server,uuid,EP,SH,path,&m));
    int fd=open(path,O_WRONLY);assert(fd>=0);uint8_t bad=255;assert(pwrite(fd,&bad,1,30)==1&&!close(fd));
    assert(put(&server,1000)==EFS_ERR_IO&&server_put_stream_seal(&server,uuid,EP,SH,30)==EFS_ERR_IO);
    assert(!unlink(path));
    /* Same UUID and stream, with no floor after unlink. */
    alarm(10);
    race_put(OTHER_SLOT);
    race_put(RETRY);
    race_put(STREAM_SEAL);
    assert(put(&server,35)==EFS_ERR_STALE&&put(&server,40)==EFS_ERR_STALE);
    /* e, order 2: the seal came first; the PUT is refused and no body appears. */
    assert(put(&server,36)==EFS_ERR_STALE);
    int body=0;if(put(&server,36)==EFS_OK)body=1;assert(body==0);
    assert(put(&server,41)==EFS_OK);
    /* The stream floor leaves the session certificate alone: the session gate (a
     * dead client's fence, kept for the D31 drain) still refuses a seq above the floor. */
    race_put(SESSION_SEAL);
    alarm(0);
    assert(put(&server,500)==EFS_ERR_STALE);
    struct efs_put_storage_guard sg={0};assert(server_put_session_begin(&server,uuid,EP,&sg)==EFS_ERR_STALE);
    assert(!server_put_stream_begin(&server,uuid,EP+1,SH,5,&og));server_put_session_end(&og);
    puts("K133 stream sequence floor: exact boundary, restart-durable, monotonic, per-stream, fail-closed, parallel slots, serialized retries and PUT/seal races PASS");
    return 0;
}
