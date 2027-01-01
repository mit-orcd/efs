#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "server_internal.h"
#include "efs/put_ticket.h"
#include "efs/kv_key.h"
#include "efs/checksum.h"
#include <errno.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>

#define PUT_SESSION_STRIPES 64u
#define PUT_SESSION_CERT_BYTES 56u
/* PUTs share the stripe through writer completion. A seal or recovery
 * sweep takes it exclusively, including the certificate and cache update.
 * Never issue a metadata RPC or acquire a slot while holding this lock. */
static pthread_rwlock_t put_session_mu[PUT_SESSION_STRIPES];
static int put_session_ready;
/* Certificates this process has written or found and then synced with
 * their parent directories, per stripe, under its write lock. A repeated seal
 * at or below such a floor is already durable: every FENCE_LOC of a revoke
 * seals the same floor once per touched shard, and three directory fsyncs
 * each, in the serial apply, made a 2,058-shard revoke take 24 s (A11
 * finding 1). Process memory only: after a restart the first seal syncs. */
#define PUT_SESSION_SEALED 4u
static struct { uint64_t path; uint8_t uuid[16]; uint64_t floor; }
    put_session_sealed[PUT_SESSION_STRIPES][PUT_SESSION_SEALED];
static unsigned put_session_sealed_next[PUT_SESSION_STRIPES];
static uint64_t sealed_path_hash(const char *path)
{
    uint64_t h=14695981039346656037ull;
    for(const unsigned char *p=(const unsigned char *)path;*p;p++)h=(h^*p)*1099511628211ull;
    return h;
}
static int sealed_durable(unsigned stripe,const char *path,const uint8_t uuid[16],uint64_t floor)
{
    uint64_t h=sealed_path_hash(path);
    for(unsigned i=0;i<PUT_SESSION_SEALED;i++)
        if(put_session_sealed[stripe][i].floor>=floor && put_session_sealed[stripe][i].path==h &&
           !memcmp(put_session_sealed[stripe][i].uuid,uuid,16))return 1;
    return 0;
}
static void sealed_note(unsigned stripe,const char *path,const uint8_t uuid[16],uint64_t floor)
{
    uint64_t h=sealed_path_hash(path);
    for(unsigned i=0;i<PUT_SESSION_SEALED;i++)
        if(put_session_sealed[stripe][i].path==h && !memcmp(put_session_sealed[stripe][i].uuid,uuid,16)) {
            if(put_session_sealed[stripe][i].floor<floor)put_session_sealed[stripe][i].floor=floor;
            return;
        }
    unsigned i=put_session_sealed_next[stripe]++%PUT_SESSION_SEALED;
    put_session_sealed[stripe][i].path=h;
    memcpy(put_session_sealed[stripe][i].uuid,uuid,16);put_session_sealed[stripe][i].floor=floor;
}
static pthread_once_t put_session_once=PTHREAD_ONCE_INIT;
static void put_session_init(void)
{
    pthread_rwlockattr_t attr;
    if(pthread_rwlockattr_init(&attr))return;
#ifdef __GLIBC__
    /* No recursive readers. A steady flow of PUTs must yield to a seal. */
    if(pthread_rwlockattr_setkind_np(&attr,PTHREAD_RWLOCK_PREFER_WRITER_NONRECURSIVE_NP))
        goto done;
#endif
    for(unsigned i=0;i<PUT_SESSION_STRIPES;i++)
        if(pthread_rwlock_init(&put_session_mu[i],&attr))goto done;
    put_session_ready=1;
done:
    pthread_rwlockattr_destroy(&attr);
}
static int storage_fence_path(struct efsd_server *s,const uint8_t uuid[16],
                             char path[EFS_MAX_PATH+80],pthread_rwlock_t **mu)
{
    if(!s || !uuid || !s->storage_path_count || !s->storage_paths[0][0])return EFS_ERR_INVAL;
    unsigned nonzero=0,hash=0;char hex[33];
    for(unsigned i=0;i<16;i++){nonzero|=uuid[i];hash=hash*33u+uuid[i];snprintf(hex+2*i,3,"%02x",uuid[i]);}
    if(!nonzero)return EFS_ERR_INVAL;
    int n=snprintf(path,EFS_MAX_PATH+80,"%s/meta/put-session/%s",s->storage_paths[0],hex);
    if(n<0 || n>=EFS_MAX_PATH+80)return EFS_ERR_INVAL;
    if(pthread_once(&put_session_once,put_session_init) || !put_session_ready)return EFS_ERR_IO;
    *mu=&put_session_mu[hash%PUT_SESSION_STRIPES];return EFS_OK;
}
/* Recovery may run while a newly admitted client seals a certificate. The
 * temporary name is not evidence that its owner has crashed: serialize with
 * that UUID's seal before deciding whether the file is abandoned. */
int server_put_session_recover_tmp(struct efsd_server *s,const char *name)
{
    if(!name || strlen(name)<38 || strncmp(name+32,".tmp.",5) || strchr(name,'/'))
        return EFS_ERR_INVAL;
    uint8_t uuid[16];
    for(unsigned i=0;i<16;i++) {
        unsigned value=0;
        for(unsigned j=0;j<2;j++) {
            unsigned char c=(unsigned char)name[2*i+j];
            if(c>='0' && c<='9')value=value*16+c-'0';
            else if(c>='a' && c<='f')value=value*16+c-'a'+10;
            else return EFS_ERR_INVAL;
        }
        uuid[i]=(uint8_t)value;
    }
    char path[EFS_MAX_PATH+80],tmp[EFS_MAX_PATH+320];pthread_rwlock_t *mu;
    int rc=storage_fence_path(s,uuid,path,&mu);if(rc!=EFS_OK)return rc;
    int n=snprintf(tmp,sizeof(tmp),"%s%s",path,name+32);
    if(n<0 || (size_t)n>=sizeof(tmp))return EFS_ERR_INVAL;
    if(pthread_rwlock_wrlock(mu))return EFS_ERR_IO;
    /* A live seal has now renamed or discarded its temporary. ENOENT is
     * normal; never remove the published certificate or weaken its floor. */
    rc=unlink(tmp)==0 || errno==ENOENT?EFS_OK:EFS_ERR_IO;
    pthread_rwlock_unlock(mu);return rc;
}
static int storage_fence_read(const char *path,const uint8_t uuid[16],uint32_t *floor)
{
    *floor=0;
    int fd=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    if(fd<0)return errno==ENOENT?EFS_OK:EFS_ERR_IO;
    struct stat st;uint8_t b[PUT_SESSION_CERT_BYTES],sum[EFS_HASH_SIZE];int rc=EFS_OK;
    if(fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_size!=sizeof(b))rc=EFS_ERR_IO;
    size_t off=0;
    while(rc==EFS_OK && off<sizeof(b)){
        ssize_t n=pread(fd,b+off,sizeof(b)-off,(off_t)off);
        if(n<0 && errno==EINTR)continue;
        if(n<=0){rc=EFS_ERR_IO;break;}off+=(size_t)n;
    }
    if(close(fd))rc=EFS_ERR_IO;
    if(rc!=EFS_OK)return rc;
    efs_hash(b,24,sum);
    if(memcmp(b,"EPF1",4) || memcmp(b+4,uuid,16) || memcmp(b+24,sum,32))return EFS_ERR_IO;
    *floor=((uint32_t)b[20]<<24)|((uint32_t)b[21]<<16)|((uint32_t)b[22]<<8)|b[23];
    return *floor?EFS_OK:EFS_ERR_IO;
}
static int put_session_sync_dir(const char *path,int configured_root)
{
    int fd=open(path,O_RDONLY|O_DIRECTORY|O_CLOEXEC|(configured_root?0:O_NOFOLLOW));
    if(fd<0)return EFS_ERR_IO;
    int rc;do{rc=fsync(fd);}while(rc<0 && errno==EINTR);
    int closed=close(fd);return rc<0 || closed?EFS_ERR_IO:EFS_OK;
}
static int put_session_sync_parents(const char *path)
{
    char dir[EFS_MAX_PATH+80];strcpy(dir,path);
    /* Seal certificate directory, meta directory and the configured root.
     * Repeat even if rename previously succeeded but its directory sync failed. */
    for(unsigned i=0;i<3;i++){
        char *slash=strrchr(dir,'/');if(!slash || slash==dir)return EFS_ERR_IO;
        *slash=0;int rc=put_session_sync_dir(dir,i==2);if(rc!=EFS_OK)return rc;
    }
    return EFS_OK;
}
/* Publish one certificate file: directories (refusing symlinks), a synced
 * temporary, then the rename. The caller syncs the parents. */
static int fence_write(const char *path,const uint8_t *b,size_t len)
{
    int rc=EFS_OK;
    char dir[EFS_MAX_PATH+80];strcpy(dir,path);*strrchr(dir,'/')=0;
    char *slash=strrchr(dir,'/');*slash=0;
    if(mkdir(dir,0755) && errno!=EEXIST)rc=EFS_ERR_IO;
    *slash='/';if(rc==EFS_OK && mkdir(dir,0755) && errno!=EEXIST)rc=EFS_ERR_IO;
    /* Refuse symlink directories before creating/replacing a certificate. */
    if(rc==EFS_OK)rc=put_session_sync_dir(dir,0);
    char tmp[EFS_MAX_PATH+96];int n=snprintf(tmp,sizeof(tmp),"%s.tmp.XXXXXX",path);
    int fd=rc==EFS_OK && n>=0 && (size_t)n<sizeof(tmp)?mkstemp(tmp):-1;
    if(fd<0)return EFS_ERR_IO;
    if(fcntl(fd,F_SETFD,FD_CLOEXEC)<0)rc=EFS_ERR_IO;
    size_t off=0;while(rc==EFS_OK && off<len){
        ssize_t wrote=write(fd,b+off,len-off);
        if(wrote<0 && errno==EINTR)continue;
        if(wrote<=0){rc=EFS_ERR_IO;break;}off+=(size_t)wrote;
    }
    int synced;do{synced=fsync(fd);}while(synced<0 && errno==EINTR);
    if(close(fd) || synced<0)rc=EFS_ERR_IO;
    if(rc==EFS_OK && rename(tmp,path))rc=EFS_ERR_IO;
    if(rc!=EFS_OK)unlink(tmp);
    return rc;
}
static int storage_fence_begin(struct efsd_server *s,const uint8_t uuid[16],
                             uint32_t epoch,struct efs_put_storage_guard *guard)
{
    if(!epoch || !guard || guard->locked || guard->slot)return EFS_ERR_INVAL;
    char path[EFS_MAX_PATH+80];pthread_rwlock_t *mu;
    int rc=storage_fence_path(s,uuid,path,&mu);if(rc!=EFS_OK)return rc;
    if(pthread_rwlock_rdlock(mu))return EFS_ERR_IO;
    uint32_t floor=0;rc=storage_fence_read(path,uuid,&floor);
    if(rc==EFS_OK && epoch<floor)rc=EFS_ERR_STALE;
    if(rc==EFS_OK)guard->locked=mu;else pthread_rwlock_unlock(mu);
    return rc;
}
void server_put_session_end(struct efs_put_storage_guard *guard)
{
    if(!guard)return;
    if(guard->locked){
        pthread_rwlock_unlock(guard->locked);
        guard->locked=NULL;
    }
    if(guard->slot){
        pthread_mutex_unlock(guard->slot);
        guard->slot=NULL;
    }
}
/* The session certificate may have been renamed but its directories not yet
 * synced (failed sync, kill): act on its floor only after they are, once per
 * (path, floor) per process via the same cache the seal uses. */
static int session_floor_durable(unsigned stripe,const char *spath,const uint8_t uuid[16],uint32_t floor)
{
    if(!floor || sealed_durable(stripe,spath,uuid,floor))return EFS_OK;
    int rc=put_session_sync_parents(spath);
    if(rc==EFS_OK)sealed_note(stripe,spath,uuid,floor);
    return rc;
}
/* K340: per ticket stream, the highest seq stored since this process started.
 * A retry reuses its ticket's seq, so a seq above the mark was never stored
 * before (the caller also needs roots no older than the process). Entries are
 * dropped when the session floor passes their epoch: every store of that
 * epoch is refused from then on, so none can come back as a retry. */
struct first_seq { uint8_t uuid[16]; uint32_t epoch, shard; uint64_t mark; };
static struct first_stripe {
    pthread_mutex_t mu; struct first_seq *e; size_t n, cap; int lost; /* an entry could not be kept: no proof here */
} first_stripes[PUT_SESSION_STRIPES]={[0 ... PUT_SESSION_STRIPES-1]={.mu=PTHREAD_MUTEX_INITIALIZER}};
static struct first_stripe *first_for(const uint8_t uuid[16])
{
    unsigned h=0;for(unsigned i=0;i<16;i++)h=h*31+uuid[i];
    return &first_stripes[h%PUT_SESSION_STRIPES];
}
int server_put_stream_first(const uint8_t uuid[16],uint32_t epoch,uint32_t shard,uint64_t seq)
{
    struct first_stripe *st=first_for(uuid);int first=0;
    pthread_mutex_lock(&st->mu);
    struct first_seq *e=NULL;
    for(size_t i=0;i<st->n && !e;i++)
        if(st->e[i].epoch==epoch && st->e[i].shard==shard && !memcmp(st->e[i].uuid,uuid,16))e=&st->e[i];
    if(e){first=seq>e->mark;if(first)e->mark=seq;}
    else {
        if(st->n==st->cap){
            size_t cap=st->cap?st->cap*2:8;
            struct first_seq *grown=realloc(st->e,cap*sizeof(*grown));
            if(grown){st->e=grown;st->cap=cap;}else st->lost=1;
        }
        if(st->n<st->cap){
            e=&st->e[st->n++];memcpy(e->uuid,uuid,16);e->epoch=epoch;e->shard=shard;e->mark=seq;first=1;
        }
    }
    if(st->lost)first=0;
    pthread_mutex_unlock(&st->mu);
    return first;
}
void server_put_stream_first_release(const uint8_t uuid[16],uint32_t floor)
{
    struct first_stripe *st=first_for(uuid);
    pthread_mutex_lock(&st->mu);
    for(size_t i=0;i<st->n;)
        if(st->e[i].epoch<floor && !memcmp(st->e[i].uuid,uuid,16))st->e[i]=st->e[--st->n];
        else i++;
    pthread_mutex_unlock(&st->mu);
}
unsigned server_put_stream_first_count(void)
{
    unsigned n=0;
    for(unsigned i=0;i<PUT_SESSION_STRIPES;i++){
        pthread_mutex_lock(&first_stripes[i].mu);n+=(unsigned)first_stripes[i].n;
        pthread_mutex_unlock(&first_stripes[i].mu);
    }
    return n;
}
/* K140: stream certificates (meta/put-stream/<uuid>.<epoch>.<shard>) of this
 * uuid whose epoch is below the durable session floor, and every temporary of
 * this uuid. begin() refuses epoch < floor through the session gate before it
 * reads a stream certificate, so such a certificate decides nothing. The caller
 * holds the uuid's stripe write lock, and every stream seal of this uuid holds it
 * across its temporary, so any temporary seen here is a crashed seal's.
 * It runs after every session seal that reaches its end (a raise, and also a
 * replayed FENCE_LOC after a restart, a miss of the sealed cache, or the FENCED
 * call of the PUT path), not only on a raise: one readdir of the directory each
 * time (0.88 ms at 5,000 files, 7.9 ms at 50,000). Best effort: a failure leaves
 * files that the next sweep removes. */
static int stream_sweep_entry(const char *dir,const char *name,uint32_t floor)
{
    const char *epoch=name+33;
    if(!strstr(epoch,".tmp.")){
        char *end;unsigned long ep=strtoul(epoch,&end,16);
        if(end!=epoch+8 || ep>=floor)return 0;
    }
    char path[EFS_MAX_PATH+160];
    return snprintf(path,sizeof(path),"%s/%s",dir,name)<(int)sizeof(path) && !unlink(path);
}
static void stream_sweep_uuid(struct efsd_server *s,const uint8_t uuid[16],uint32_t floor)
{
    char dir[EFS_MAX_PATH+80],hex[33];
    server_put_stream_first_release(uuid,floor);
    for(unsigned i=0;i<16;i++)snprintf(hex+2*i,3,"%02x",uuid[i]);
    if(snprintf(dir,sizeof(dir),"%s/meta/put-stream",s->storage_paths[0])>=(int)sizeof(dir))return;
    DIR *d=opendir(dir);if(!d)return;
    struct dirent *e;int removed=0;
    while((e=readdir(d)))
        if(!strncmp(e->d_name,hex,32) && e->d_name[32]=='.')removed|=stream_sweep_entry(dir,e->d_name,floor);
    closedir(d);
    if(removed)put_session_sync_dir(dir,0);
}
/* Startup: a crash between the session floor and the sweep (or a seal that died
 * with its temporary) leaves files no later floor raise will visit. */
void server_put_stream_sweep_all(struct efsd_server *s)
{
    char dir[EFS_MAX_PATH+80];
    if(snprintf(dir,sizeof(dir),"%s/meta/put-stream",s->storage_paths[0])>=(int)sizeof(dir))return;
    DIR *d=opendir(dir);if(!d)return;
    struct dirent *e;int removed=0;
    while((e=readdir(d))){
        uint8_t uuid[16];unsigned ok=strlen(e->d_name)>33 && e->d_name[32]=='.',b;
        for(unsigned i=0;ok && i<16;i++){ok=sscanf(e->d_name+2*i,"%2x",&b)==1;uuid[i]=(uint8_t)b;}
        if(!ok)continue;
        char path[EFS_MAX_PATH+80];pthread_rwlock_t *mu;uint32_t floor=0;
        if(storage_fence_path(s,uuid,path,&mu)!=EFS_OK)continue;
        if(pthread_rwlock_wrlock(mu))continue;
        /* a damaged session certificate keeps its streams: fail closed */
        int rc=storage_fence_read(path,uuid,&floor);
        if(rc==EFS_OK)rc=session_floor_durable((unsigned)(mu-put_session_mu),path,uuid,floor);
        if(rc==EFS_OK)removed|=stream_sweep_entry(dir,e->d_name,floor);
        pthread_rwlock_unlock(mu);
    }
    closedir(d);
    if(removed)put_session_sync_dir(dir,0);
}
static int storage_fence_seal(struct efsd_server *s,const uint8_t uuid[16],uint32_t floor)
{
    if(!floor)return EFS_ERR_INVAL;
    char path[EFS_MAX_PATH+80];pthread_rwlock_t *mu;
    int rc=storage_fence_path(s,uuid,path,&mu);if(rc!=EFS_OK)return rc;
    unsigned stripe=(unsigned)(mu-put_session_mu);
    if(pthread_rwlock_wrlock(mu))return EFS_ERR_IO;
    uint32_t old=0;rc=storage_fence_read(path,uuid,&old);
    if(rc==EFS_OK && floor<=old && sealed_durable(stripe,path,uuid,floor)) {
        pthread_rwlock_unlock(mu);return EFS_OK;
    }
    if(rc==EFS_OK && floor>old){
        uint8_t b[PUT_SESSION_CERT_BYTES]={0};memcpy(b,"EPF1",4);memcpy(b+4,uuid,16);
        b[20]=(uint8_t)(floor>>24);b[21]=(uint8_t)(floor>>16);b[22]=(uint8_t)(floor>>8);b[23]=(uint8_t)floor;
        efs_hash(b,24,b+24);
        rc=fence_write(path,b,sizeof(b));
    }
    if(rc==EFS_OK)rc=put_session_sync_parents(path);
    /* The file was fsynced before its rename, or read back from disk; with
     * its parents synced, the larger floor is durable. */
    if(rc==EFS_OK){sealed_note(stripe,path,uuid,floor>old?floor:old);stream_sweep_uuid(s,uuid,floor>old?floor:old);}
    pthread_rwlock_unlock(mu);return rc;
}

int server_put_session_begin(struct efsd_server *s,const uint8_t uuid[16],uint32_t epoch,
                             struct efs_put_storage_guard *guard)
{return storage_fence_begin(s,uuid,epoch,guard);}
int server_put_session_fence(struct efsd_server *s,const uint8_t uuid[16],uint32_t floor)
{
    if (s && s->member_mode == EFS_MEMBER_MODE_METADATA)
        return uuid && floor ? EFS_OK : EFS_ERR_INVAL;
    return storage_fence_seal(s, uuid, floor);
}
int server_put_session_floor(struct efsd_server *s,const uint8_t uuid[16],uint32_t *floor)
{
    char path[EFS_MAX_PATH+80];pthread_rwlock_t *mu;
    if(!floor)return EFS_ERR_INVAL;
    *floor=0;int rc=storage_fence_path(s,uuid,path,&mu);if(rc!=EFS_OK)return rc;
    if(pthread_rwlock_rdlock(mu))return EFS_ERR_IO;
    rc=storage_fence_read(path,uuid,floor);pthread_rwlock_unlock(mu);
    return rc;
}

/* K133: per-stream sequence floor. A stream is (uuid, session epoch, lane
 * shard); the group's orphan record at seq s proves every ticket of it up to
 * s is retired (retire_head retires in order and writes the same floor), so
 * no PUT of seq <= s may land again on a member that sealed s. One 68-byte
 * certificate per stream under meta/put-stream/, written like the session
 * certificate (synced file, rename, synced parents) and read and written
 * under the uuid's stripe lock. A seal waits for every in-flight reader
 * to complete its store. Later readers see the new floor.
 * Removed once the session floor passes the epoch (stream_sweep_uuid, K140). */
#define PUT_STREAM_CERT_BYTES 68u
static int stream_floor_path(struct efsd_server *s,const uint8_t uuid[16],uint32_t epoch,uint32_t shard,
                             char path[EFS_MAX_PATH+80],pthread_rwlock_t **mu)
{
    char base[EFS_MAX_PATH+80];int rc=storage_fence_path(s,uuid,base,mu);if(rc!=EFS_OK)return rc;
    char hex[33];for(unsigned i=0;i<16;i++)snprintf(hex+2*i,3,"%02x",uuid[i]);
    int n=snprintf(path,EFS_MAX_PATH+80,"%s/meta/put-stream/%s.%08x.%08x",s->storage_paths[0],hex,epoch,shard);
    return n<0 || n>=EFS_MAX_PATH+80?EFS_ERR_INVAL:EFS_OK;
}
static void stream_cert_fill(uint8_t b[PUT_STREAM_CERT_BYTES],const uint8_t uuid[16],uint32_t epoch,
                             uint32_t shard,uint64_t seq)
{
    memset(b,0,PUT_STREAM_CERT_BYTES);memcpy(b,"EPF2",4);memcpy(b+4,uuid,16);
    for(unsigned i=0;i<4;i++){b[20+i]=(uint8_t)(epoch>>(24-8*i));b[24+i]=(uint8_t)(shard>>(24-8*i));}
    for(unsigned i=0;i<8;i++)b[28+i]=(uint8_t)(seq>>(56-8*i));
    efs_hash(b,36,b+36);
}
static int stream_floor_read(const char *path,const uint8_t uuid[16],uint32_t epoch,uint32_t shard,uint64_t *floor)
{
    *floor=0;
    int fd=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    if(fd<0)return errno==ENOENT?EFS_OK:EFS_ERR_IO;
    struct stat st;uint8_t b[PUT_STREAM_CERT_BYTES],want[PUT_STREAM_CERT_BYTES];int rc=EFS_OK;
    if(fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_size!=sizeof(b))rc=EFS_ERR_IO;
    size_t off=0;
    while(rc==EFS_OK && off<sizeof(b)){
        ssize_t n=pread(fd,b+off,sizeof(b)-off,(off_t)off);
        if(n<0 && errno==EINTR)continue;
        if(n<=0){rc=EFS_ERR_IO;break;}off+=(size_t)n;
    }
    if(close(fd))rc=EFS_ERR_IO;
    if(rc!=EFS_OK)return rc;
    uint64_t seq=0;for(unsigned i=0;i<8;i++)seq=seq<<8|b[28+i];
    stream_cert_fill(want,uuid,epoch,shard,seq);
    if(memcmp(b,want,sizeof(b)) || !seq)return EFS_ERR_IO;
    *floor=seq;return EFS_OK;
}
int server_put_stream_begin(struct efsd_server *s,const uint8_t uuid[16],uint32_t epoch,uint32_t shard,
                            uint64_t seq,struct efs_put_storage_guard *guard)
{
    int rc=storage_fence_begin(s,uuid,epoch,guard);if(rc!=EFS_OK)return rc;
    char path[EFS_MAX_PATH+80];pthread_rwlock_t *mu;uint64_t floor=0;
    rc=stream_floor_path(s,uuid,epoch,shard,path,&mu);
    if(rc==EFS_OK)rc=stream_floor_read(path,uuid,epoch,shard,&floor);
    if(rc==EFS_OK && seq<=floor)rc=EFS_ERR_STALE;
    if(rc!=EFS_OK)server_put_session_end(guard);
    return rc;
}

/* All ticketed PUTs use export 1. Two deliveries of the same physical
 * fragment must serialize before K340 classifies the first write and
 * chooses a root, through the return of the writer. Hash collisions only
 * add serialization. These locks are separate from the writer's own
 * retire locks, which are acquired later on a different thread. */
#define PUT_SLOT_STRIPES 4096u
static pthread_mutex_t put_slots[PUT_SLOT_STRIPES] = {
    [0 ... PUT_SLOT_STRIPES-1] = PTHREAD_MUTEX_INITIALIZER
};
static pthread_mutex_t *put_slot_lock(const struct efs_put_ticket *ticket,uint32_t fi)
{
    uint64_t h=ticket->ino*0x9e3779b97f4a7c15ULL + ticket->ci;
    h=(h*EFS_NUM_FRAGMENTS+fi)*0x9e3779b97f4a7c15ULL + ticket->object;
    h^=h>>32;
    return &put_slots[h%PUT_SLOT_STRIPES];
}

int server_put_fragment_begin(struct efsd_server *s,const struct efs_put_ticket *ticket,
                              uint32_t fi,struct efs_put_storage_guard *guard)
{
    if(!ticket || fi>=EFS_NUM_FRAGMENTS || !guard || guard->locked || guard->slot)
        return EFS_ERR_INVAL;
    /* Queue duplicates outside the session. A seal never takes the slot,
     * so it can drain all current stores. Check both floors after waiting. */
    pthread_mutex_t *slot=put_slot_lock(ticket,fi);
    if(pthread_mutex_lock(slot))return EFS_ERR_IO;
    int rc=server_put_stream_begin(s,ticket->id.client_uuid,ticket->id.session_epoch,
        efs_kv_lane_shard(ticket->ino,ticket->ci%EFS_META_LANES),ticket->id.seq,guard);
    if(rc==EFS_OK)guard->slot=slot;
    else pthread_mutex_unlock(slot);
    return rc;
}

int server_put_stream_seal(struct efsd_server *s,const uint8_t uuid[16],uint32_t epoch,uint32_t shard,uint64_t seq)
{
    if(!epoch || !seq)return EFS_ERR_INVAL;
    char path[EFS_MAX_PATH+80];pthread_rwlock_t *mu;
    int rc=stream_floor_path(s,uuid,epoch,shard,path,&mu);if(rc!=EFS_OK)return rc;
    unsigned stripe=(unsigned)(mu-put_session_mu);
    /* An epoch below the durable session floor is refused by the session gate
     * for every seq: no certificate is needed, and writing one would leak it. */
    char spath[EFS_MAX_PATH+80];pthread_rwlock_t *smu;uint32_t sfloor=0;
    rc=storage_fence_path(s,uuid,spath,&smu);if(rc!=EFS_OK || smu!=mu)return EFS_ERR_INVAL;
    if(pthread_rwlock_wrlock(mu))return EFS_ERR_IO;
    uint64_t old=0;rc=storage_fence_read(spath,uuid,&sfloor);
    if(rc==EFS_OK && epoch<sfloor)rc=session_floor_durable((unsigned)(mu-put_session_mu),spath,uuid,sfloor);
    if(rc==EFS_OK && epoch<sfloor){pthread_rwlock_unlock(mu);return EFS_OK;}
    if(rc!=EFS_OK){pthread_rwlock_unlock(mu);return rc;}
    if(rc==EFS_OK)rc=stream_floor_read(path,uuid,epoch,shard,&old);
    if(rc==EFS_OK && seq<=old && sealed_durable(stripe,path,uuid,seq)){pthread_rwlock_unlock(mu);return EFS_OK;}
    if(rc==EFS_OK && seq>old){
        uint8_t b[PUT_STREAM_CERT_BYTES];stream_cert_fill(b,uuid,epoch,shard,seq);
        rc=fence_write(path,b,sizeof(b));
    }
    if(rc==EFS_OK)rc=put_session_sync_parents(path);
    if(rc==EFS_OK)sealed_note(stripe,path,uuid,seq>old?seq:old);
    pthread_rwlock_unlock(mu);return rc;
}
int server_put_stream_floor(struct efsd_server *s,const uint8_t uuid[16],uint32_t epoch,uint32_t shard,uint64_t *floor)
{
    char path[EFS_MAX_PATH+80];pthread_rwlock_t *mu;
    if(!floor)return EFS_ERR_INVAL;
    *floor=0;int rc=stream_floor_path(s,uuid,epoch,shard,path,&mu);if(rc!=EFS_OK)return rc;
    if(pthread_rwlock_rdlock(mu))return EFS_ERR_IO;
    rc=stream_floor_read(path,uuid,epoch,shard,floor);pthread_rwlock_unlock(mu);
    return rc;
}
