/* Real production shard finalization: every path fences data and names.
 * The benchmark-only O_SYNC option remains outside production flags. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#include <sys/vfs.h>
static unsigned file_syncs,directory_syncs,sync_opens;
static int booting;
static const char *fail_open_path;
static int fail_open_errno;
static int fail_file,fail_directory,fail_directory_at,interrupt_directory,fail_directory_close;
static int barrier_open(const char *path,int flags,...)
{
    int mode=0;
    if(flags&O_CREAT) {va_list ap;va_start(ap,flags);mode=va_arg(ap,int);va_end(ap);}
    if((flags&O_SYNC)==O_SYNC)sync_opens++;
    if(fail_open_errno && fail_open_path && !strcmp(path,fail_open_path)) {errno=fail_open_errno;return -1;}
    return open(path,flags,mode);
}
static int barrier_sync(int fd)
{
    struct stat st;assert(!fstat(fd,&st));
    if(S_ISDIR(st.st_mode)) {
        directory_syncs++;
        assert(booting || file_syncs); /* never publish the name before fencing bytes */
        if(interrupt_directory) {interrupt_directory--;errno=EINTR;return -1;}
        if(fail_directory || directory_syncs==(unsigned)fail_directory_at) {errno=EIO;return -1;}
    } else {
        file_syncs++;
        if(fail_file) {errno=EIO;return -1;}
    }
    return fsync(fd);
}
static int barrier_close(int fd)
{
    struct stat st;assert(!fstat(fd,&st));int rc=close(fd);
    if(fail_directory_close && S_ISDIR(st.st_mode)) {errno=EIO;return -1;}
    return rc;
}
#define open barrier_open
#define fsync barrier_sync
#define close barrier_close
#include "../src/server/storage_roots.c"
#include "../src/server/store.c"
#include "../src/server/cluster_nodes.c"
#include "../src/server/meta_nodes.c"
#include "../src/server/reclaim.c"
int server_raft_host_store_failed(void){return 0;}
#include "../src/server/segment_store.c"
#include "test_tmpdir.h"
#undef open
#undef fsync
#undef close
/* Async acknowledgement on a real XFS directory ($TMPDIR): syncfs and the
 * epoch record need a real filesystem. Returns 0 when not XFS (SKIP). */
/* A valid I25 record for a 4 KiB test payload. */
static void test_record(const uint8_t *data, uint8_t rec[EFS_FRAG_RECORD_BYTES])
{
    struct efs_frag_ident id={.kind=EFS_FRAG_KIND_CHUNK,.space=1,.object=42,.generation=7,
        .payload_len=4096,.coding_profile=EFS_FRAG_PROFILE_K2F1};
    uint8_t d[EFS_SUM_SIZE];efs_sum(data,4096,d);
    assert(!efs_frag_record_encode(&id,d,rec));
}
static int async_put(struct put_sync_root *r, const char *path, uint8_t *data)
{
    uint8_t rec[EFS_FRAG_RECORD_BYTES];test_record(data,rec);
    struct shard_io_arg a={.buf=data,.len=4096,.is_write=1,.rec=rec,.sync_root=r};
    strcpy(a.path,path);shard_io_thread(&a);
    return a.result;
}
/* The verifier is a clean durability lineage, not just process identity.
 * Every configured root must agree before any new running record is written. */
static void test_clean_verifier_selection(void)
{
    char base[EFS_TEST_PATH];efs_test_path(base,sizeof(base),"efs-verifier-XXXXXX");assert(efs_test_mkdtemp(base));
    struct efsd_server *server=calloc(1,sizeof(*server));assert(server);
    server->storage_path_count=2;
    struct put_sync_root roots[2]={0};
    char paths[2][EFS_MAX_PATH+32];uint64_t epoch=77;
    for(unsigned i=0;i<2;i++) {
        snprintf(server->storage_paths[i],EFS_MAX_PATH,"%s/r%u",base,i);
        assert(!mkdir(server->storage_paths[i],0755));
        snprintf(paths[i],sizeof(paths[i]),"%s/%s",server->storage_paths[i],PUT_SYNC_RECORD);
        roots[i].record_fd=open(paths[i],O_CREAT|O_RDWR,0644);assert(roots[i].record_fd>=0);
        roots[i].boot=1;roots[i].verifier=101;roots[i].root_count=2;
        assert(!put_sync_record_write(&roots[i],3,1));
    }
    assert(!put_sync_reuse_epoch(server,&epoch) && epoch==101);
    roots[0].boot++;roots[1].boot++; /* arbitrarily many clean restarts */
    assert(!put_sync_record_write(&roots[0],4,1));assert(!put_sync_record_write(&roots[1],4,1));
    assert(!put_sync_reuse_epoch(server,&epoch) && epoch==101);
    assert(!put_sync_record_write(&roots[1],4,0));
    assert(!put_sync_reuse_epoch(server,&epoch) && !epoch);
    assert(!put_sync_record_write(&roots[1],4,1));
    server->storage_path_count=1;assert(!put_sync_reuse_epoch(server,&epoch) && !epoch);
    /* K490: the count of reads that found nothing lives as long as the verifier: the largest of the roots'. */
    uint64_t finds[2]={3,5};roots[0].finds=&finds[0];roots[1].finds=&finds[1];
    server->storage_path_count=2;
    assert(!put_sync_record_write(&roots[0],4,1));assert(!put_sync_record_write(&roots[1],4,1));
    server->put_lost_finds=0;assert(!put_sync_reuse_epoch(server,&epoch) && epoch==101 && server->put_lost_finds==5);
    assert(!put_sync_record_write(&roots[0],4,0));
    server->put_lost_finds=0;assert(!put_sync_reuse_epoch(server,&epoch) && !epoch && !server->put_lost_finds);
    assert(!put_sync_record_write(&roots[0],4,1));
    /* A fragment no root holds counts one find. */
    struct efs_export nowhere={.id=1};uint8_t got[64],cks[EFS_SUM_SIZE];uint32_t len=sizeof(got);int sum_ok=0;
    assert(read_fragment_verified(server,&nowhere,4097,0,0,got,&len,cks,&sum_ok)==EFS_ERR_NOT_FOUND);
    assert(server->put_lost_finds==1);
    server->storage_path_count=2;roots[1].verifier=102;
    assert(!put_sync_record_write(&roots[1],4,1));assert(!put_sync_reuse_epoch(server,&epoch) && !epoch);
    roots[1].verifier=101;assert(!put_sync_record_write(&roots[1],4,1));
    uint8_t byte;assert(pread(roots[1].record_fd,&byte,1,23)==1);byte^=1;
    assert(pwrite(roots[1].record_fd,&byte,1,23)==1);
    assert(put_sync_reuse_epoch(server,&epoch)==EFS_ERR_IO && !epoch);
    assert(!put_sync_record_write(&roots[1],4,1));
    assert(!ftruncate(roots[1].record_fd,80));assert(put_sync_reuse_epoch(server,&epoch)==EFS_ERR_IO);
    /* Older record versions are refused, never migrated or reused. */
    char legacy[PUT_SYNC_RECORD_LEN];memset(legacy,' ',sizeof(legacy));
    int n=snprintf(legacy,sizeof(legacy),"efs-durable-epoch v1 boot=1 seq=3 time_ns=4 clean=1");
    legacy[n]=' ';legacy[sizeof(legacy)-1]='\n';
    assert(pwrite(roots[1].record_fd,legacy,sizeof(legacy),0)==sizeof(legacy));
    assert(put_sync_reuse_epoch(server,&epoch)==EFS_ERR_IO && !epoch);
    assert(!put_sync_record_write(&roots[1],4,1));
    assert(pwrite(roots[1].record_fd,"EFSDUR02",8,0)==8);
    assert(put_sync_reuse_epoch(server,&epoch)==EFS_ERR_IO && !epoch);
    for(unsigned i=0;i<2;i++){close(roots[i].record_fd);assert(!unlink(paths[i]));}
    assert(!put_sync_reuse_epoch(server,&epoch) && !epoch);
    for(unsigned i=0;i<2;i++)assert(!rmdir(server->storage_paths[i]));
    free(server);assert(!rmdir(base));
}

/* A startup refused after attach (quota, listen, join...) must not leave
 * the roots marked as an unclean boot: that fences COMMIT (EIO) until W71
 * recovery, for a boot that wrote nothing. Before serving, the exit
 * handler restores the previous record; a touched or serving boot does not. */
/* A syncer thread left running on a struct about to be memset keeps barriering
 * the reused root (a stray syncfs success showed up as durable_seq in the back-off case). */
static void quiesce(struct put_sync_root *r)
{
    if(!r->thread_started || r->stop)return;
    pthread_mutex_lock(&r->mu);r->stop=1;pthread_cond_broadcast(&r->cv);pthread_mutex_unlock(&r->mu);
    pthread_join(r->thread,NULL);
}
static void reattach(struct put_sync_root *r,const char *root)
{
    quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    booting=1;put_sync_attach(r,root,101,1,0);booting=0;assert(r->fd>=0);put_sync_state[0]=1;
}
static void abandon_reset(void){put_sync_serving=0;put_sync_stopped=0;}
static void test_startup_abandon(uint8_t *data)
{
    char root[1024],path[1100],rec[1100];
    efs_test_path(root,sizeof(root),"efs-abandon-XXXXXX");assert(efs_test_mkdtemp(root));
    snprintf(rec,sizeof(rec),"%s/%s",root,PUT_SYNC_RECORD);
    struct put_sync_root *r=&put_sync_roots[0];struct put_sync_record record;int fd;
    /* Abandon syncs the root after removing a record: no new name whose
     * bytes would need fencing first (barrier_sync's ordering check). */
    file_syncs=1;
    /* Fresh root: abandoning the first boot removes the record it created. */
    abandon_reset();booting=1;put_sync_attach(r,root,101,1,0);booting=0;put_sync_state[0]=1;
    assert(r->fd>=0 && !r->prev_existed && !access(rec,F_OK));
    server_put_sync_abandon();assert(access(rec,F_OK) && errno==ENOENT);
    /* Clean predecessor (boot 1 stopped clean), then a refused boot 2. */
    abandon_reset();reattach(r,root);server_put_sync_stop(NULL);
    fd=open(rec,O_RDONLY);assert(fd>=0 && !put_sync_record_read(fd,&record));close(fd);
    assert(record.boot==1 && record.clean);
    abandon_reset();reattach(r,root);assert(r->boot==2 && r->prev_clean);
    fd=open(rec,O_RDONLY);assert(fd>=0 && !put_sync_record_read(fd,&record));close(fd);
    assert(record.boot==2 && !record.clean); /* attach marked boot 2 running */
    server_put_sync_abandon();
    fd=open(rec,O_RDONLY);assert(fd>=0 && !put_sync_record_read(fd,&record));close(fd);
    assert(record.boot==1 && record.clean);
    abandon_reset();reattach(r,root);
    assert(r->prev_clean && !r->recovery_uncertain && r->boot==2);
    /* Serving began: an exit is no longer provably write-free. */
    server_put_sync_serving();server_put_sync_abandon();
    abandon_reset();reattach(r,root);assert(!r->prev_clean && r->recovery_uncertain);
    /* Restore an honest clean lineage for the next case (fresh record). */
    quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;assert(!unlink(rec));
    abandon_reset();booting=1;put_sync_attach(r,root,101,1,0);booting=0;put_sync_state[0]=1;
    server_put_sync_stop(NULL);abandon_reset();reattach(r,root);
    /* A boot that acknowledged a PUT is never restored, even before serving. */
    snprintf(path,sizeof(path),"%s/data/a/g1",root);
    snprintf(path+strlen(root),sizeof(path)-strlen(root),"/data");mkdir(path,0755);
    snprintf(path,sizeof(path),"%s/data/a",root);mkdir(path,0755);
    snprintf(path,sizeof(path),"%s/data/a/g1",root);
    assert(async_put(r,path,data)==EFS_OK);
    server_put_sync_abandon();
    abandon_reset();reattach(r,root);assert(!r->prev_clean && r->recovery_uncertain);
    /* An orderly stop makes the exit handler a no-op. */
    put_sync_state[0]=1;server_put_sync_stop(NULL);server_put_sync_abandon();
    abandon_reset();reattach(r,root);assert(r->recovery_uncertain);
    /* A corrupt previous record is never resurrected as clean. */
    quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    fd=open(rec,O_WRONLY|O_TRUNC);assert(fd>=0 && write(fd,"bad",3)==3);close(fd);
    abandon_reset();booting=1;put_sync_attach(r,root,101,1,0);booting=0;assert(r->fd<0);
    server_put_sync_abandon();
    char got[4]={0};fd=open(rec,O_RDONLY);assert(fd>=0 && read(fd,got,3)==3);close(fd);
    assert(!memcmp(got,"bad",3));
    unlink(path);snprintf(path,sizeof(path),"%s/data/a",root);rmdir(path);
    snprintf(path,sizeof(path),"%s/data",root);rmdir(path);
    assert(!unlink(rec));assert(!rmdir(root));abandon_reset();
    puts("store durability: refused startup restores the previous record; touched, serving or stopped boots stay fenced PASS");
}

/* A failing syncfs(root) is retried with back-off, not in a tight loop, and a
 * later success is still noticed (the error stays sticky for COMMIT). */
static void test_barrier_backoff(void)
{
    char root[1024],rec[1100];
    efs_test_path(root,sizeof(root),"efs-backoff-XXXXXX");assert(efs_test_mkdtemp(root));
    snprintf(rec,sizeof(rec),"%s/%s",root,PUT_SYNC_RECORD);
    struct put_sync_root *r=&put_sync_roots[0];
    quiesce(r);
    abandon_reset();memset(r,0,sizeof(*r));put_sync_window_ms=20;
    booting=1;put_sync_attach(r,root,101,1,0);booting=0;assert(r->fd>=0);put_sync_state[0]=1;
    pthread_mutex_lock(&r->mu);int fd=r->fd;r->fd=-1;pthread_mutex_unlock(&r->mu); /* syncfs: EBADF */
    uint64_t t0=put_sync_now_ns();put_sync_note(r,4096);
    /* Wait for the observed state, not a wall-clock window: under load the retry thread may run late. */
    uint64_t fails=0,delay=0,t1=0;
    for(int i=0;i<10000 && fails<3;i++){
        pthread_mutex_lock(&r->mu);fails=r->failures;delay=r->retry_delay_ns;t1=put_sync_now_ns();pthread_mutex_unlock(&r->mu);
        if(fails<3)usleep(1000);
    }
    pthread_mutex_lock(&r->mu);
    assert(fails>=3); /* 10 s timeout fails the test */
    assert(r->error && !r->durable_seq);
    /* failures and retry_delay_ns change together under mu: delay doubled per failure from MIN, capped at MAX. */
    uint64_t want=PUT_SYNC_BACKOFF_MIN_NS;for(uint64_t k=1;k<fails && want<PUT_SYNC_BACKOFF_MAX_NS;k++)want=want*2>PUT_SYNC_BACKOFF_MAX_NS?PUT_SYNC_BACKOFF_MAX_NS:want*2;
    assert(delay==want && delay>=PUT_SYNC_BACKOFF_MIN_NS && delay<=PUT_SYNC_BACKOFF_MAX_NS);
    /* A tight loop would reach 3 failures at once; back-off needs >= 20 ms window + 50 + 100 ms (load only delays). */
    assert(t1-t0>=150000000ull);
    r->fd=fd;pthread_mutex_unlock(&r->mu);
    /* The retry's success is noticed (accounting, back-off reset) but, once a barrier failed in this
     * boot, never names a later seq (K110): durable_seq and the record stay where they were. */
    for(int i=0;i<100;i++){pthread_mutex_lock(&r->mu);uint64_t d=r->synced_bytes;pthread_mutex_unlock(&r->mu);if(d)break;usleep(100000);}
    pthread_mutex_lock(&r->mu);
    assert(r->synced_bytes && r->error && !r->retry_delay_ns && !r->durable_seq);
    pthread_mutex_unlock(&r->mu);
    {struct put_sync_record rr;int rfd=open(rec,O_RDONLY);assert(rfd>=0 && !put_sync_record_read(rfd,&rr));close(rfd);assert(!rr.seq);}
    server_put_sync_stop(NULL);abandon_reset();
    assert(!unlink(rec));assert(!rmdir(root));
    puts("store durability: failed syncfs retries with back-off, success is noticed, error stays sticky, record never raised PASS");
}

static int test_async_durability(uint8_t *data)
{
    char root[1024],path[1100],rec[1100];
    const char *stores=getenv("EFS_STORE_ROOT"); /* this case needs the data volume's XFS */
    if(stores && *stores){snprintf(root,sizeof(root),"%s/efs-async-XXXXXX",stores);assert(efs_test_mkdtemp(root));}
    else{efs_test_path(root,sizeof(root),"efs-async-XXXXXX");assert(efs_test_mkdtemp(root));}
    struct statfs fs;assert(!statfs(root,&fs));
    if((unsigned long)fs.f_type!=XFS_SUPER_MAGIC_){assert(!rmdir(root));return 0;}
    put_sync_window_ms=100;put_sync_window_bytes=1ull<<20;
    struct put_sync_root *r=&put_sync_roots[0];
    booting=1;put_sync_attach(r,root,101,1,0);booting=0;
    assert(r->fd>=0 && r->boot==1 && r->prev_clean && r->seq==1 && !r->durable_seq);
    put_sync_state[0]=1;
    snprintf(rec,sizeof(rec),"%s/%s",root,PUT_SYNC_RECORD);assert(!access(rec,F_OK));
    /* New fragment: acknowledged with no fsync, counted unsynced. */
    snprintf(path,sizeof(path),"%s/data/a/f1",root);
    file_syncs=directory_syncs=0;assert(async_put(r,path,data)==EFS_OK);
    assert(!file_syncs && !directory_syncs && r->cur_frags+r->inflight_frags==1);
    /* COMMIT: one barrier makes it durable. */
    assert(put_sync_commit_root(r)==EFS_OK && r->durable_seq>=1 && !r->cur_frags && !r->inflight_frags);
    uint64_t b=r->barriers;assert(b>=1);
    /* Nothing new: COMMIT returns without a barrier. */
    assert(put_sync_commit_root(r)==EFS_OK && r->barriers==b);
    /* Overwrite of an existing name is asynchronous too; the barrier's
     * record fdatasync flushes the device cache for it. */
    file_syncs=directory_syncs=0;assert(async_put(r,path,data)==EFS_OK);
    assert(!file_syncs && !directory_syncs && r->cur_frags+r->inflight_frags==1);
    assert(put_sync_commit_root(r)==EFS_OK && !r->cur_frags && !r->inflight_frags);
    b=r->barriers;
    /* The window alone triggers a barrier (no COMMIT). */
    snprintf(path,sizeof(path),"%s/data/a/f2",root);assert(async_put(r,path,data)==EFS_OK);
    /* The syncer writes these under mu: poll them under it. */
    for(int i=0;i<200;i++){pthread_mutex_lock(&r->mu);int open_frags=r->cur_frags||r->inflight_frags;pthread_mutex_unlock(&r->mu);if(!open_frags)break;usleep(10000);}
    pthread_mutex_lock(&r->mu);
    assert(!r->cur_frags && !r->inflight_frags && r->barriers>b && r->synced_bytes==r->acked_bytes);
    pthread_mutex_unlock(&r->mu);
    /* Clean stop marks the record clean. */
    server_put_sync_stop(NULL);
    struct put_sync_record record;int fd=open(rec,O_RDONLY);assert(fd>=0);
    assert(!put_sync_record_read(fd,&record));close(fd);
    assert(record.boot==1 && record.clean && record.verifier==101 && record.roots==1);
    close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    /* Restart after a clean stop: next boot, not fenced. */
    booting=1;put_sync_attach(r,root,101,1,0);booting=0;
    assert(r->fd>=0 && r->boot==2 && r->prev_clean && !r->recovery_uncertain);
    put_sync_state[0]=1;
    /* A failed barrier is sticky until restart: COMMIT fails even after a
     * later barrier succeeds; PUTs stay asynchronous. */
    snprintf(path,sizeof(path),"%s/data/a/f3",root);assert(async_put(r,path,data)==EFS_OK);
    int saved=r->fd;r->fd=-1;
    assert(put_sync_commit_root(r)==EFS_ERR_IO && r->error && r->failures>=1);
    r->fd=saved;
    snprintf(path,sizeof(path),"%s/data/a/f4",root);
    file_syncs=directory_syncs=0;assert(async_put(r,path,data)==EFS_OK);
    assert(!file_syncs && !directory_syncs);
    assert(put_sync_commit_root(r)==EFS_ERR_IO);
    server_put_sync_stop(NULL);
    close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    /* Unclean previous stop (the failed barrier left clean=0): the root is
     * fenced until K36 recovery verifies the store. */
    snprintf(path,sizeof(path),"%s/data/a/f5",root);
    booting=1;put_sync_attach(r,root,101,1,0);booting=0;
    assert(r->fd>=0 && r->boot==3 && !r->prev_clean && r->recovery_uncertain);
    put_sync_state[0]=1;
    assert(server_put_sync_uncertain());
    /* A fresh client must not mistake an empty new-boot counter for durable
     * old data. Even a successful new barrier cannot clear uncertainty. */
    assert(put_sync_commit_root(r)==EFS_ERR_IO);
    assert(async_put(r,path,data)==EFS_OK);
    assert(put_sync_commit_root(r)==EFS_ERR_IO);
    /* Nor an orderly stop: the record stays unclean across restarts. */
    server_put_sync_stop(NULL);
    close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    booting=1;put_sync_attach(r,root,101,1,0);booting=0;
    assert(r->fd>=0 && !r->prev_clean && r->recovery_uncertain && r->boot==4);
    put_sync_state[0]=1;
    assert(put_sync_commit_root(r)==EFS_ERR_IO);
    /* Verified recovery clears the fence: COMMIT and the orderly stop's
     * clean record follow, and the next boot starts unfenced. */
    {
        struct efsd_server *one=calloc(1,sizeof(*one));char why[160];assert(one);
        one->storage_path_count=1;strcpy(one->storage_paths[0],root);
        assert(server_put_sync_identity(one,why,sizeof(why))==EFS_OK);
        one->storage_path_count=2;
        assert(server_put_sync_identity(one,why,sizeof(why))!=EFS_OK);free(one);
    }
    server_put_sync_recovered();
    assert(!server_put_sync_uncertain() && put_sync_commit_root(r)==EFS_OK);
    assert(async_put(r,path,data)==EFS_OK && put_sync_commit_root(r)==EFS_OK);
    server_put_sync_stop(NULL);
    close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    booting=1;put_sync_attach(r,root,101,1,0);booting=0;
    assert(r->fd>=0 && r->prev_clean && !r->recovery_uncertain && r->boot==5);
    put_sync_state[0]=1;server_put_sync_stop(NULL);
    close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    for(int i=1;i<=5;i++){snprintf(path,sizeof(path),"%s/data/a/f%d",root,i);unlink(path);}
    snprintf(path,sizeof(path),"%s/data/a",root);assert(!rmdir(path));
    snprintf(path,sizeof(path),"%s/data",root);assert(!rmdir(path));
    /* A truncated epoch record cannot default to a clean predecessor. */
    int badfd=open(rec,O_WRONLY|O_TRUNC);assert(badfd>=0);assert(write(badfd,"bad",3)==3);close(badfd);
    put_sync_attach(r,root,101,1,0);assert(r->fd<0);
    assert(!unlink(rec));assert(!rmdir(root));
    return 1;
}
/* K110: the barrier history across unclean restarts. A kill leaves the
 * predecessor's last completed barrier in the next boot's record; it is
 * served only after verified recovery that dropped no file it covers, is
 * forgotten otherwise, and is not trusted by a boot that follows an
 * unvalidated one. */
static void history_attach(struct put_sync_root *r,const char *root,uint64_t verifier)
{
    quiesce(r);if(r->fd>0){close(r->fd);close(r->record_fd);}
    memset(r,0,sizeof(*r));put_sync_state[0]=0;
    booting=1;put_sync_attach(r,root,verifier,1,0);booting=0;assert(r->fd>=0);put_sync_state[0]=1;
}
static void history_record(struct put_sync_root *r,struct put_sync_record *out)
{
    int fd=open(r->root,O_RDONLY);(void)fd;
    char rec[1100];snprintf(rec,sizeof(rec),"%s/%s",r->root,PUT_SYNC_RECORD);
    fd=open(rec,O_RDONLY);assert(fd>=0 && !put_sync_record_read(fd,out));close(fd);
}
static void test_barrier_history(void)
{
    char root[1024],file[1200];
    efs_test_path(root,sizeof(root),"efs-history-XXXXXX");assert(efs_test_mkdtemp(root));
    struct put_sync_root *r=&put_sync_roots[0];struct put_sync_record rec;
    struct efs_data_commit_history out[EFS_DATA_COMMIT_HISTORY_MAX];
    memset(r,0,sizeof(*r));
    /* Boot 1 completes a barrier at seq 5, then is killed (record unclean). */
    history_attach(r,root,11);assert(r->boot==1 && !r->ring_n && r->ring_ok);
    assert(!put_sync_record_write(r,5,0));
    /* Boot 2: the predecessor is named, unvalidated and not served. */
    history_attach(r,root,22);
    assert(r->boot==2 && r->recovery_uncertain && r->ring_n==1 && !r->ring_ok &&
           r->ring[0].verifier==11 && r->ring[0].position==efs_put_pos(1,5));
    history_record(r,&rec);assert(rec.ring_n==1 && !rec.ring_ok);
    assert(!server_put_sync_history(out));
    /* Verified recovery with no covered drop validates it, durably. */
    server_put_sync_recovered();
    assert(server_put_sync_history(out)==1 && out[0].verifier==11 && out[0].root==0 &&
           out[0].position==efs_put_pos(1,5));
    history_record(r,&rec);assert(rec.ring_n==1 && rec.ring_ok);
    /* Boot 2 completes a barrier at 7 and is killed: boot 3 holds both. */
    assert(!put_sync_record_write(r,7,0));
    history_attach(r,root,33);
    assert(r->ring_n==2 && r->ring[0].verifier==22 && r->ring[0].position==efs_put_pos(2,7) &&
           r->ring[1].verifier==11 && r->ring[1].position==efs_put_pos(1,5) && !r->ring_ok);
    /* Recovery that dropped a file the barriers cover forgets the history. */
    put_sync_void(r,"test",0);server_put_sync_recovered();
    assert(!server_put_sync_history(out));history_record(r,&rec);assert(!rec.ring_n && rec.ring_ok);
    /* Boot 3 killed before its recovery finished: boot 4 trusts only boot 3. */
    history_attach(r,root,33);assert(!put_sync_record_write(r,2,0));
    history_attach(r,root,44);
    assert(r->ring_n==1 && r->ring[0].verifier==33);
    assert(!put_sync_record_write(r,3,0));
    history_attach(r,root,55);assert(r->ring_n==1 && r->ring[0].verifier==44 && !r->ring_ok);
    server_put_sync_recovered();assert(server_put_sync_history(out)==1);
    /* A clean stop keeps the validated history for the retained verifier. */
    server_put_sync_stop(NULL);history_record(r,&rec);assert(rec.clean && rec.ring_n==1);
    history_attach(r,root,55);
    assert(r->prev_clean && r->ring_n==1 && r->ring[0].verifier==44 && r->ring_ok);
    server_put_sync_stop(NULL);
    /* The drop rule: a file written before the predecessor's last record is
     * covered by it, a newer one is not (r->covered_until_ns). */
    history_attach(r,root,66);assert(r->covered_until_ns && !r->covered_drops);
    struct efsd_server *s=calloc(1,sizeof(*s));assert(s);
    assert(!pthread_mutex_init(&s->lock,NULL));
    s->storage_path_count=1;strcpy(s->storage_paths[0],root);
    s->node_count=1;s->nodes[0].id=s->id=1;
    struct target attached={0};s->storage_roots[0]=&attached;
    struct server_recovery_files c={0};
    snprintf(file,sizeof(file),"%s/old",root);
    {int fd=open(file,O_CREAT|O_WRONLY,0644);assert(fd>=0);close(fd);}
    struct timespec before[2]={{.tv_sec=(time_t)(r->covered_until_ns/1000000000ull)-5},{.tv_sec=(time_t)(r->covered_until_ns/1000000000ull)-5}};
    assert(!utimensat(AT_FDCWD,file,before,0));
    /* A newer file is not covered: the ring stays. */
    char old[1200];snprintf(old,sizeof(old),"%s",file);
    snprintf(file,sizeof(file),"%s/new",root);
    {int fd=open(file,O_CREAT|O_WRONLY,0644);assert(fd>=0);close(fd);}
    struct timespec later[2]={{.tv_sec=(time_t)(r->covered_until_ns/1000000000ull)+5},{.tv_sec=(time_t)(r->covered_until_ns/1000000000ull)+5}};
    assert(!utimensat(AT_FDCWD,file,later,0));
    assert(r->ring_ok && r->ring_n>0 && server_put_sync_history(out)>0);
    booting=1;assert(!server_recovery_drop(s,file,0,0,&c));booting=0;
    assert(r->covered_drops==0 && r->ring_n>0);
    /* A covered file dropped after the fence cleared (ring_ok already set, no
     * recovered() to follow) forgets the history at once, in memory and on disk. */
    booting=1;assert(!server_recovery_drop(s,old,0,0,&c));booting=0;
    assert(r->covered_drops==1 && !r->ring_n && !server_put_sync_history(out));
    history_record(r,&rec);assert(!rec.ring_n);
    /* A file under no known root cannot be attributed: every root forgets. */
    server_put_sync_stop(NULL);history_attach(r,root,67);assert(r->ring_n>0 && r->ring_ok);
    char stray[1200];snprintf(stray,sizeof(stray),"%s.stray",root);
    {int fd=open(stray,O_CREAT|O_WRONLY,0644);assert(fd>=0);close(fd);}
    booting=1;assert(!server_recovery_drop(s,stray,0,0,&c));booting=0;
    assert(!r->ring_n && !server_put_sync_history(out));history_record(r,&rec);assert(!rec.ring_n);
    /* A published fragment lost without a mark (recovery.c) voids through the same call. */
    server_put_sync_stop(NULL);history_attach(r,root,68);assert(r->ring_n>0);
    server_put_sync_void_all("test");assert(!r->ring_n);history_record(r,&rec);assert(!rec.ring_n);
    /* Positions: the ack names the root and the open epoch of this boot. */
    assert(server_put_sync_position(s,0)==efs_put_ack_make(0,efs_put_pos(r->boot,r->seq)));
    assert(!server_put_sync_position(s,1) && !server_put_sync_position(s,0xff));
    free(s);
    server_put_sync_stop(NULL);quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    snprintf(file,sizeof(file),"%s/%s",root,PUT_SYNC_RECORD);assert(!unlink(file));
    assert(!rmdir(root));
    puts("store durability: barrier history chain, validation by verified recovery, covered-drop rule, ack positions PASS");
}

/* K110: once a barrier failed in this boot, no later barrier may be named, in
 * the record or in durable_seq. Linux reports a writeback error once, so the
 * next syncfs can return 0 although pages of the failed one were dropped; a
 * successor that offered (V, pos(boot, later seq)) would have the client count
 * fragments of the failed barrier durable. */
static void test_failed_barrier_not_named(void)
{
    char root[1024];
    efs_test_path(root,sizeof(root),"efs-hfail-XXXXXX");assert(efs_test_mkdtemp(root));
    struct put_sync_root *r=&put_sync_roots[0];struct put_sync_record rec;
    struct efs_data_commit_history out[EFS_DATA_COMMIT_HISTORY_MAX];
    memset(r,0,sizeof(*r));put_sync_window_ms=20;
    history_attach(r,root,201);
    put_sync_note(r,4096);assert(put_sync_commit_root(r)==EFS_OK);       /* barrier 1 completes */
    uint64_t good=r->durable_seq;assert(good>=1);
    history_record(r,&rec);assert(rec.seq==good);
    /* The next barrier's syncfs fails (EBADF); a later one succeeds. */
    pthread_mutex_lock(&r->mu);int fd=r->fd;r->fd=-1;pthread_mutex_unlock(&r->mu);
    put_sync_note(r,4096);assert(put_sync_commit_root(r)==EFS_ERR_IO);
    pthread_mutex_lock(&r->mu);assert(r->error && r->durable_seq==good);
    uint64_t bytes=r->synced_bytes;r->fd=fd;pthread_mutex_unlock(&r->mu);
    for(int i=0;i<200;i++){pthread_mutex_lock(&r->mu);uint64_t b=r->synced_bytes;pthread_mutex_unlock(&r->mu);if(b>bytes)break;usleep(50000);}
    pthread_mutex_lock(&r->mu);
    assert(r->synced_bytes>bytes && !r->retry_delay_ns);                 /* the successful retry ran */
    assert(r->durable_seq==good && r->error);                            /* ...and named nothing */
    pthread_mutex_unlock(&r->mu);
    history_record(r,&rec);assert(rec.seq==good);
    /* Killed here (no clean stop): the successor offers the last good barrier, nothing later. */
    history_attach(r,root,202);server_put_sync_recovered();
    assert(server_put_sync_history(out)==1 && out[0].verifier==201 &&
           out[0].position==efs_put_pos(1,good));
    server_put_sync_stop(NULL);quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    char f[1200];snprintf(f,sizeof(f),"%s/%s",root,PUT_SYNC_RECORD);assert(!unlink(f));assert(!rmdir(root));
    put_sync_window_ms=200;
    puts("store durability: K110 a failed barrier is never followed by a named one (record, durable_seq, successor) PASS");
}

/* K110: recovered() writes the verdict without lowering the seq a barrier
 * wrote since (it keeps the seq the record names, not a snapshot of durable_seq). */
static void test_recovered_keeps_record_seq(void)
{
    char root[1024];
    efs_test_path(root,sizeof(root),"efs-hkeep-XXXXXX");assert(efs_test_mkdtemp(root));
    struct put_sync_root *r=&put_sync_roots[0];struct put_sync_record rec;
    memset(r,0,sizeof(*r));
    history_attach(r,root,211);assert(!put_sync_record_write(r,3,0));
    history_attach(r,root,212);
    /* A barrier wrote seq 9 to the record; durable_seq (under mu) has not caught up yet. */
    assert(!put_sync_record_put(r,9,0,0));assert(r->durable_seq==0);
    server_put_sync_recovered();
    history_record(r,&rec);assert(rec.seq==9 && rec.ring_ok);
    server_put_sync_stop(NULL);quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    char f[1200];snprintf(f,sizeof(f),"%s/%s",root,PUT_SYNC_RECORD);assert(!unlink(f));assert(!rmdir(root));
    puts("store durability: K110 verdict write keeps the record's seq PASS");
}

/* K110: a record never pairs a voided ring with ring_ok=1. The ring and its
 * flag change together under rec_mu and the writer reads both under rec_mu;
 * a barrier racing the verdict could otherwise write the voided entries as
 * validated. Stress form (the interleaving is not made deterministic): a
 * writer thread rewrites the record continuously while the main thread
 * re-arms an unvalidated ring, voids it and validates, and a reader checks
 * that no record on disk says validated with entries. */
static struct put_sync_root *stress_root;
static int stress_stop; /* atomic */
static void *stress_writer(void *arg)
{
    (void)arg;
    while(!__atomic_load_n(&stress_stop,__ATOMIC_ACQUIRE))(void)put_sync_record_put(stress_root,PUT_SYNC_KEEP_SEQ,0,0);
    return NULL;
}
static void test_record_ring_pair(void)
{
    char root[1024];
    efs_test_path(root,sizeof(root),"efs-hpair-XXXXXX");assert(efs_test_mkdtemp(root));
    struct put_sync_root *r=&put_sync_roots[0];
    memset(r,0,sizeof(*r));
    history_attach(r,root,221);assert(!put_sync_record_write(r,4,0));
    history_attach(r,root,222);assert(r->ring_n==1);
    stress_root=r;__atomic_store_n(&stress_stop,0,__ATOMIC_RELEASE);
    pthread_t t;assert(!pthread_create(&t,NULL,stress_writer,NULL));
    char f[1200];snprintf(f,sizeof(f),"%s/%s",root,PUT_SYNC_RECORD);
    int fd=open(f,O_RDONLY);assert(fd>=0);
    for(int i=0;i<100;i++){
        pthread_mutex_lock(&r->mu);pthread_mutex_lock(&r->rec_mu);   /* re-arm: an unvalidated ring, as attach leaves it */
        r->ring[0].verifier=221;r->ring[0].position=efs_put_pos(1,4);r->ring_n=1;r->ring_ok=0;
        r->recovery_uncertain=1;
        pthread_mutex_unlock(&r->rec_mu);pthread_mutex_unlock(&r->mu);
        put_sync_void(r,"test",0);                                   /* a covered file dropped */
        server_put_sync_recovered();                                 /* the verdict */
        for(int k=0;k<10;k++){
            struct put_sync_record rec;
            if(!put_sync_record_read(fd,&rec))assert(!(rec.ring_ok && rec.ring_n));
        }
    }
    __atomic_store_n(&stress_stop,1,__ATOMIC_RELEASE);pthread_join(t,NULL);close(fd);
    server_put_sync_stop(NULL);quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    assert(!unlink(f));assert(!rmdir(root));
    puts("store durability: K110 record ring/flag pair PASS");
}

/* K328: a drop that voids the barrier history happens only once the voided
 * record is durable. The record write fails: a read-only record_fd (EBADF). */
static int k328_break(struct put_sync_root *r)
{
    char rec[1100];snprintf(rec,sizeof(rec),"%s/%s",r->root,PUT_SYNC_RECORD);
    int ro=open(rec,O_RDONLY);assert(ro>=0);
    pthread_mutex_lock(&r->rec_mu);int good=r->record_fd;r->record_fd=ro;pthread_mutex_unlock(&r->rec_mu);
    return good;
}
static void k328_repair(struct put_sync_root *r,int good)
{
    pthread_mutex_lock(&r->rec_mu);int ro=r->record_fd;r->record_fd=good;pthread_mutex_unlock(&r->rec_mu);
    close(ro);
}
/* A validated one-entry history, in memory and on disk (ring_ok=1): after
 * verified recovery, or (clean) inherited by a start after an orderly stop. */
static void k328_history(struct put_sync_root *r,const char *root,int clean)
{
    struct put_sync_record rec;
    char f[1200];snprintf(f,sizeof(f),"%s/%s",root,PUT_SYNC_RECORD);
    if(r->fd>0){server_put_sync_stop(NULL);quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;assert(!unlink(f));}
    history_attach(r,root,301);assert(!put_sync_record_write(r,5,0));
    history_attach(r,root,302);server_put_sync_recovered();
    if(clean){server_put_sync_stop(NULL);history_attach(r,root,302);assert(r->prev_clean && !r->recovery_uncertain);}
    history_record(r,&rec);assert(rec.ring_ok && rec.ring_n==1);
}
static void test_void_write_fails(void)
{
    char root[1024],old[1200],stray[1200];
    efs_test_path(root,sizeof(root),"efs-hvoid-XXXXXX");assert(efs_test_mkdtemp(root));
    snprintf(old,sizeof(old),"%s/old",root);snprintf(stray,sizeof(stray),"%s.stray",root);
    struct put_sync_root *r=&put_sync_roots[0];struct put_sync_record rec;
    struct efs_data_commit_history out[EFS_DATA_COMMIT_HISTORY_MAX];
    memset(r,0,sizeof(*r));
    struct efsd_server *s=calloc(1,sizeof(*s));assert(s);
    assert(!pthread_mutex_init(&s->lock,NULL));
    s->storage_path_count=1;strcpy(s->storage_paths[0],root);
    s->node_count=1;s->nodes[0].id=s->id=1;
    struct target attached={0};s->storage_roots[0]=&attached;
    struct server_recovery_files c={0};
    /* 1: a covered file, after verified recovery. It stays, so does the record. */
    k328_history(r,root,0);
    {int fd=open(old,O_CREAT|O_WRONLY,0644);assert(fd>=0);close(fd);}
    struct timespec before[2]={{.tv_sec=(time_t)(r->covered_until_ns/1000000000ull)-5},{.tv_sec=(time_t)(r->covered_until_ns/1000000000ull)-5}};
    assert(!utimensat(AT_FDCWD,old,before,0));
    int good=k328_break(r);
    booting=1;assert(server_recovery_drop(s,old,0,0,&c)==EFS_ERR_IO);booting=0;
    assert(!access(old,F_OK) && !c.dropped && !r->covered_drops);
    history_record(r,&rec);assert(rec.ring_ok && rec.ring_n==1);
    assert(!server_put_sync_history(out) && put_sync_commit_root(r)==EFS_ERR_IO);
    k328_repair(r,good);
    /* The retry voids on disk, then unlinks. */
    booting=1;assert(!server_recovery_drop(s,old,0,0,&c));booting=0;
    assert(access(old,F_OK) && c.dropped==1);
    history_record(r,&rec);assert(!rec.ring_n);
    puts("store durability: K328 covered drop with a failing record write keeps file and record PASS");
    /* 2: nothing left in memory after the failed void; the next one still writes. */
    k328_history(r,root,0);
    good=k328_break(r);server_put_sync_void_all("test");k328_repair(r,good);
    history_record(r,&rec);assert(rec.ring_n==1);
    server_put_sync_void_all("test");
    history_record(r,&rec);assert(!rec.ring_n);
    puts("store durability: K328 a void after a failed one writes the record PASS");
    /* 3: a clean start, no recovery; a file under no known root. Then a crash:
     * the file is still there and the next boot's drop voids before unlinking. */
    k328_history(r,root,1);
    {int fd=open(stray,O_CREAT|O_WRONLY,0644);assert(fd>=0);close(fd);}
    good=k328_break(r);
    booting=1;assert(server_recovery_drop(s,stray,0,0,&c)==EFS_ERR_IO);booting=0;
    assert(!access(stray,F_OK) && c.dropped==1);
    history_record(r,&rec);assert(rec.ring_ok && rec.ring_n==1);
    k328_repair(r,good);
    history_attach(r,root,303);assert(r->recovery_uncertain && r->ring_n && !access(stray,F_OK));
    booting=1;assert(!server_recovery_drop(s,stray,0,0,&c));booting=0;
    assert(access(stray,F_OK));history_record(r,&rec);assert(!rec.ring_n);
    puts("store durability: K328 clean start with a failing record write keeps the file PASS");
    free(s);
    server_put_sync_stop(NULL);quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    snprintf(old,sizeof(old),"%s/%s",root,PUT_SYNC_RECORD);assert(!unlink(old));assert(!rmdir(root));
}

/* K110 fail closed: a record that cannot be trusted is refused or forgotten,
 * a history never crosses a layout change, a wiped store has none, the ring
 * is bounded, an ack inside the open window is not covered by the durable
 * seq, and the record never names a barrier whose sync failed. */
static void test_barrier_history_fail_closed(void)
{
    char root[1024],file[1200];
    efs_test_path(root,sizeof(root),"efs-hclosed-XXXXXX");assert(efs_test_mkdtemp(root));
    snprintf(file,sizeof(file),"%s/%s",root,PUT_SYNC_RECORD);
    struct put_sync_root *r=&put_sync_roots[0];struct put_sync_record rec;
    struct efs_data_commit_history out[EFS_DATA_COMMIT_HISTORY_MAX];
    memset(r,0,sizeof(*r));
    /* Wiped store: no record, so no history and no ring. */
    history_attach(r,root,11);assert(!r->ring_n && !server_put_sync_history(out));
    assert(!put_sync_record_write(r,5,0));
    history_attach(r,root,22);server_put_sync_recovered();
    assert(server_put_sync_history(out)==1 && out[0].verifier==11);
    /* The same record, unlinked (store wiped): the next boot has nothing. */
    quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    assert(!unlink(file));
    history_attach(r,root,33);assert(!r->ring_n && !server_put_sync_history(out));
    /* Layout change: another root count, or another place in the storage list,
     * inherits nothing from the record (it would attribute a barrier to a
     * root it never covered). */
    assert(!put_sync_record_write(r,4,0));
    quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    booting=1;put_sync_attach(r,root,44,2,0);booting=0;assert(r->fd>=0);
    assert(!r->ring_n && r->recovery_uncertain);
    assert(!put_sync_record_write(r,6,0));   /* roots=2 index=0 */
    quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));
    booting=1;put_sync_attach(r,root,55,2,1);booting=0;assert(r->fd>=0);
    assert(!r->ring_n);                       /* index 0 -> 1 */
    assert(!put_sync_record_write(r,6,0));
    quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));
    booting=1;put_sync_attach(r,root,66,2,1);booting=0;assert(r->fd>=0);
    assert(r->ring_n==1 && r->ring[0].verifier==55);   /* same layout: inherited */
    quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));
    /* The record on disk after the boot above names its layout and ring. */
    int fd=open(file,O_RDWR);assert(fd>=0 && !put_sync_record_read(fd,&rec));
    assert(rec.roots==2 && rec.index==1 && rec.ring_n==1);
    /* A record that fails its checksum, is short, or has another magic or
     * version is refused; attach then refuses to serve. */
    uint8_t good[PUT_SYNC_RECORD_LEN],bad[PUT_SYNC_RECORD_LEN];
    assert(pread(fd,good,sizeof(good),0)==(ssize_t)sizeof(good));
    memcpy(bad,good,sizeof(bad));bad[60]^=1;                    /* ring_ok byte */
    assert(pwrite(fd,bad,sizeof(bad),0)==(ssize_t)sizeof(bad) && put_sync_record_read(fd,&rec)==EFS_ERR_IO);
    memcpy(bad,good,sizeof(bad));bad[100]^=0x80;                /* a ring entry */
    assert(pwrite(fd,bad,sizeof(bad),0)==(ssize_t)sizeof(bad) && put_sync_record_read(fd,&rec)==EFS_ERR_IO);
    memcpy(bad,good,sizeof(bad));memcpy(bad,"EFSDUR02",8);
    assert(pwrite(fd,bad,sizeof(bad),0)==(ssize_t)sizeof(bad) && put_sync_record_read(fd,&rec)==EFS_ERR_IO);
    memcpy(bad,good,sizeof(bad));memcpy(bad,"EFSDUR03",8);
    assert(pwrite(fd,bad,sizeof(bad),0)==(ssize_t)sizeof(bad) && put_sync_record_read(fd,&rec)==EFS_ERR_IO);
    memcpy(bad,good,sizeof(bad));
    assert(pwrite(fd,bad,sizeof(bad),0)==(ssize_t)sizeof(bad) && !put_sync_record_read(fd,&rec));
    assert(!ftruncate(fd,PUT_SYNC_RECORD_LEN-8) && put_sync_record_read(fd,&rec)==EFS_ERR_IO);
    assert(!ftruncate(fd,PUT_SYNC_RECORD_LEN+8) && put_sync_record_read(fd,&rec)==EFS_ERR_IO);
    memcpy(bad,good,sizeof(bad));bad[8]^=1;                     /* boot, checksum stale */
    assert(!ftruncate(fd,0) && pwrite(fd,bad,sizeof(bad),0)==(ssize_t)sizeof(bad));
    close(fd);
    memset(r,0,sizeof(*r));put_sync_state[0]=0;
    booting=1;put_sync_attach(r,root,77,2,1);booting=0;assert(r->fd<0);   /* refused */
    memset(r,0,sizeof(*r));
    assert(!unlink(file));
    /* Bound: the ring keeps the 7 newest predecessors, newest first; the
     * older ones are not offered. */
    for(uint64_t v=1;v<=10;v++) {
        history_attach(r,root,100+v);
        if(v>1)server_put_sync_recovered();
        assert(!put_sync_record_write(r,v,0));
    }
    history_attach(r,root,200);server_put_sync_recovered();
    assert(r->ring_n==EFS_DATA_COMMIT_RING &&
           server_put_sync_history(out)==EFS_DATA_COMMIT_RING);
    for(uint32_t k=0;k<EFS_DATA_COMMIT_RING;k++)
        assert(out[k].verifier==110-k && out[k].position==efs_put_pos(10-k,10-k));
    for(uint32_t k=0;k<EFS_DATA_COMMIT_RING;k++)assert(out[k].verifier>=104);
    history_record(r,&rec);assert(rec.ring_n==EFS_DATA_COMMIT_RING);
    /* A root in a barrier error or still fenced offers nothing. */
    r->error=1;assert(!server_put_sync_history(out));r->error=0;
    r->recovery_uncertain=1;assert(!server_put_sync_history(out));r->recovery_uncertain=0;
    assert(server_put_sync_history(out)==EFS_DATA_COMMIT_RING);
    /* An ack inside the open window is above everything the durable seq
     * covers; a barrier raises durable_seq to it and no further. */
    struct efsd_server *s=calloc(1,sizeof(*s));assert(s);
    s->storage_path_count=1;strcpy(s->storage_paths[0],root);
    uint64_t ack=server_put_sync_position(s,0),pos=ack&EFS_PUT_POS_MASK;
    assert(pos==efs_put_pos(r->boot,r->seq) && (pos&((1ull<<40)-1))>r->durable_seq);
    put_sync_note(r,4096);                      /* a fragment joins the open epoch */
    assert(put_sync_commit_root(r)==EFS_OK);
    assert(r->durable_seq==(pos&((1ull<<40)-1)));
    uint64_t ack2=server_put_sync_position(s,0);
    assert((ack2&EFS_PUT_POS_MASK)>pos);        /* the next window is a later position */
    /* The record names the barrier that completed, not the failed one. */
    history_record(r,&rec);assert(rec.seq==r->durable_seq);
    assert(!put_sync_record_put(r,r->durable_seq,0,0));
    history_record(r,&rec);assert(rec.seq==r->durable_seq);
    /* Boot above the 16-bit counter or no barrier: no ack. */
    r->boot=70000;assert(!server_put_sync_position(s,0));r->boot=1;
    free(s);
    server_put_sync_stop(NULL);quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    assert(!unlink(file));assert(!rmdir(root));
    puts("store durability: K110 fail closed (wiped store, layout change, checksum, version, truncation, bound, open window, failed sync) PASS");
}
/* K36: the local half of verified recovery. Real fragment names under a
 * root: a valid file is kept, a torn one (truncated), one whose record names
 * another object, one with a flipped payload byte and one whose digest
 * differs from the published one are dropped and their bytes given back;
 * a foreign name is counted and left alone; an absent fragment is absent. */
static void write_frag(struct efsd_server *s,efs_ino_t ino,uint32_t ci,uint32_t fi,uint64_t gen,
                       uint64_t rec_ino,const uint8_t *data,char *path,size_t n)
{
    struct efs_export ex={.id=1};uint8_t rec[EFS_FRAG_RECORD_BYTES],d[EFS_SUM_SIZE];
    efs_tls_chunk_gen=gen;fragment_path_at(s,0,&ex,ino,ci,fi,path,n);
    struct efs_frag_ident id;fragment_ident(&ex,rec_ino,ci,fi,4096,&id);efs_tls_chunk_gen=0;
    efs_sum(data,4096,d);assert(!efs_frag_record_encode(&id,d,rec));
    make_dir_for_file(path);
    uint8_t tail[4096]={0};memcpy(tail,rec,sizeof(rec)); /* payload || 4 KiB tail page */
    int fd=open(path,O_CREAT|O_TRUNC|O_WRONLY,0644);assert(fd>=0);
    assert(write(fd,data,4096)==4096 && write(fd,tail,sizeof(tail))==(ssize_t)sizeof(tail));close(fd);
}
static void test_recovery_local(uint8_t *data)
{
    char root[1024],good[8192],torn[8192],other[8192],flip[8192],pub[8192],foreign[8300];
    efs_test_path(root,sizeof(root),"efs-recovery-XXXXXX");assert(efs_test_mkdtemp(root));
    struct efsd_server *s=calloc(1,sizeof(*s));assert(s);
    assert(!pthread_mutex_init(&s->lock,NULL));
    s->storage_path_count=1;strcpy(s->storage_paths[0],root);
    s->node_count=1;s->nodes[0].id=s->id=1;s->nodes[0].used=1<<20;
    write_frag(s,12345,7,1,0x77,12345,data,good,sizeof(good));
    write_frag(s,12345,8,1,0x78,12345,data,torn,sizeof(torn));
    assert(!truncate(torn,4096+100));
    write_frag(s,12345,9,1,0x79,99999,data,other,sizeof(other));
    write_frag(s,12345,10,1,0x7a,12345,data,flip,sizeof(flip));
    {int fd=open(flip,O_WRONLY);assert(fd>=0 && pwrite(fd,"X",1,100)==1);close(fd);}
    write_frag(s,12345,11,1,0x7b,12345,data,pub,sizeof(pub));
    snprintf(foreign,sizeof(foreign),"%s.sum",good);
    {int fd=open(foreign,O_CREAT|O_WRONLY,0644);assert(fd>=0);close(fd);}
    struct server_recovery_files c={0};int stop=0;
    booting=1; /* recovery removes names, nothing to fence first */
    assert(server_recovery_scan_local(s,&c,&stop)==EFS_OK);
    /* The torn file is no fragment size: its whole size goes back. */
    assert(c.checked==5 && c.dropped==3 && c.foreign==1 && c.bytes_dropped==4196+2*4096);
    assert(!access(good,F_OK) && !access(pub,F_OK) && !access(foreign,F_OK));
    assert(access(torn,F_OK) && access(other,F_OK) && access(flip,F_OK));
    assert(s->nodes[0].used==(1<<20)-4196-2*4096);
    /* Against the published digest: matching is proven, another is dropped. */
    uint8_t want[EFS_SUM_SIZE],wrong[EFS_SUM_SIZE];efs_sum(data,4096,want);
    memcpy(wrong,want,sizeof(wrong));wrong[0]^=1;
    memset(&c,0,sizeof(c));
    assert(server_recovery_fragment_check(s,1,12345,7,1,0x77,want,&c)==EFS_OK && !c.dropped);
    assert(server_recovery_fragment_check(s,1,12345,11,1,0x7b,wrong,&c)==EFS_ERR_NOT_FOUND &&
           c.dropped==1 && access(pub,F_OK));
    assert(server_recovery_fragment_check(s,1,12345,8,1,0x78,want,&c)==EFS_ERR_NOT_FOUND);
    /* AZ: a read error proves nothing, so no verdict deletes the file: the
     * chunk and segment wrappers and the scan report IO and keep it. */
    {
        static const int errs[]={EIO,EACCES,EMFILE};
        uint8_t seg[8192],ssum[EFS_SUM_SIZE];char sp[EFS_MAX_PATH+128];int created=0;
        memset(seg,0x5a,sizeof(seg));efs_sum(seg,sizeof(seg),ssum);
        server_segment_path(s,0,0x1234,1,0,sp,sizeof(sp));
        assert(sg_write(s,sp,0,0x1234,1,0,seg,sizeof(seg),ssum,&created)==EFS_OK && created);
        uint64_t used=s->nodes[0].used;
        for(unsigned i=0;i<sizeof(errs)/sizeof(errs[0]);i++){
            fail_open_errno=errs[i];
            memset(&c,0,sizeof(c));
            fail_open_path=good;
            assert(server_recovery_fragment_check(s,1,12345,7,1,0x77,want,&c)==EFS_ERR_IO && !c.dropped);
            assert(server_recovery_scan_local(s,&c,&stop)==EFS_ERR_IO && !c.dropped);
            fail_open_path=sp;
            assert(server_segment_recovery_check(s,0,0x1234,1,0,ssum,&c)==EFS_ERR_IO && !c.dropped);
            fail_open_errno=0;
            assert(!access(good,F_OK) && !access(sp,F_OK) && s->nodes[0].used==used);
        }
        memset(&c,0,sizeof(c));
        assert(server_segment_recovery_check(s,0,0x1234,1,0,ssum,&c)==EFS_OK && !c.dropped);
        /* Wrong bytes remain provable and dropped. */
        {int fd=open(sp,O_WRONLY);assert(fd>=0 && pwrite(fd,"X",1,100)==1);close(fd);}
        assert(server_segment_recovery_check(s,0,0x1234,1,0,ssum,&c)==EFS_ERR_NOT_FOUND && c.dropped==1 && access(sp,F_OK));
    }
    /* Idempotent: a second pass (a crash during recovery) changes nothing. */
    memset(&c,0,sizeof(c));
    assert(server_recovery_scan_local(s,&c,&stop)==EFS_OK && c.checked==1 && !c.dropped);
    booting=0;
    unlink(good);unlink(foreign);
    char cmd[1200];snprintf(cmd,sizeof(cmd),"rm -rf '%s'",root);assert(!system(cmd));
    assert(!pthread_mutex_destroy(&s->lock));free(s);
    puts("store durability: K36 local recovery keeps proven fragments, drops torn, misnamed, corrupt and mismatching ones PASS");
}


/* K344: a restarted member proves named fragments of an earlier incarnation (DATA_PROVE): identity from
 * the client's record, never the file's header; one barrier per message; a failed barrier proves nothing. */
static void prove_write(struct efsd_server *s,efs_ino_t ino,uint32_t ci,uint32_t fi,uint64_t name_gen,uint64_t rec_gen,
                        const uint8_t *data,uint32_t len,char *path,size_t n)
{
    struct efs_export ex={.id=1};uint8_t rec[EFS_FRAG_RECORD_BYTES],d[EFS_SUM_SIZE];
    efs_tls_chunk_gen=rec_gen;struct efs_frag_ident id;fragment_ident(&ex,ino,ci,fi,len,&id);
    efs_tls_chunk_gen=name_gen;fragment_path_at(s,0,&ex,ino,ci,fi,path,n);efs_tls_chunk_gen=0;
    efs_sum(data,len,d);assert(!efs_frag_record_encode(&id,d,rec));
    make_dir_for_file(path);
    uint8_t *file=calloc(1,(size_t)len+4096);assert(file);memcpy(file,data,len);memcpy(file+len,rec,sizeof(rec));
    int fd=open(path,O_CREAT|O_TRUNC|O_WRONLY,0644);assert(fd>=0);
    assert(write(fd,file,(size_t)len+4096)==(ssize_t)((size_t)len+4096));close(fd);free(file);
}
static struct server_prove_item prove_item(efs_ino_t ino,uint32_t ci,uint32_t fi,uint64_t gen,const uint8_t *data,uint32_t len)
{
    struct server_prove_item it={.ino=ino,.object=gen,.ci=ci,.fi=fi,.fragment_len=len};
    efs_sum(data,len,it.sum);it.mark=server_fragment_retire_mark(1,ino,ci,fi);return it;
}
static void test_k344_prove(void)
{
    char root[1024],p[8300];
    efs_test_path(root,sizeof(root),"efs-prove-XXXXXX");assert(efs_test_mkdtemp(root));
    struct put_sync_root *r=&put_sync_roots[0];memset(r,0,sizeof(*r));
    history_attach(r,root,401);
    struct efsd_server *s=calloc(1,sizeof(*s));assert(s);assert(!pthread_mutex_init(&s->lock,NULL));
    s->storage_path_count=1;strcpy(s->storage_paths[0],root);s->node_count=1;s->nodes[0].id=s->id=1;
    struct efs_export ex={.id=1};const uint32_t L=server_frag_len(&ex,500);assert(L==65536);
    /* L+4096: the wrong-length case below hashes that many bytes of it. */
    uint8_t *data;assert(!posix_memalign((void **)&data,4096,L+4096));memset(data,0x5c,L+4096);
    uint8_t *other=malloc(L);assert(other);memset(other,0x6d,L);
    struct server_prove_item it[6];
    /* Good fragments, a missing one, a flipped byte, a truncated file, another generation under the name. */
    prove_write(s,500,1,0,0x11,0x11,data,L,p,sizeof(p));                       /* good */
    prove_write(s,500,2,1,0x12,0x12,data,L,p,sizeof(p));                       /* good, second root entry of the batch */
    it[0]=prove_item(500,1,0,0x11,data,L);it[1]=prove_item(500,2,1,0x12,data,L);
    it[2]=prove_item(500,3,2,0x13,data,L);                                      /* missing */
    prove_write(s,500,4,0,0x14,0x14,data,L,p,sizeof(p));
    {int fd=open(p,O_WRONLY);assert(fd>=0 && pwrite(fd,"X",1,100)==1);close(fd);}   /* one byte flipped */
    it[3]=prove_item(500,4,0,0x14,data,L);
    prove_write(s,500,5,1,0x15,0x15,data,L,p,sizeof(p));assert(!truncate(p,L-4096));   /* truncated */
    it[4]=prove_item(500,5,1,0x15,data,L);
    prove_write(s,500,6,2,0x16,0x99,data,L,p,sizeof(p));                       /* header names generation 0x99: not this object */
    it[5]=prove_item(500,6,2,0x16,data,L);
    uint64_t barriers=r->barriers;
    assert(server_store_prove(s,&ex,it,6)==EFS_OK);
    assert(it[0].verdict==EFS_PROVE_PROVEN && it[1].verdict==EFS_PROVE_PROVEN);
    assert(it[2].verdict==EFS_PROVE_ABSENT && it[3].verdict==EFS_PROVE_ABSENT);
    assert(it[4].verdict==EFS_PROVE_ABSENT && it[5].verdict==EFS_PROVE_ABSENT);
    assert(r->barriers==barriers+1);                                            /* one barrier for the whole message */
    /* Same slot, the ticket's generation is another one: not proven, whatever the neighbour holds. */
    prove_write(s,500,7,0,0x17,0x17,data,L,p,sizeof(p));
    it[0]=prove_item(500,7,0,0x18,data,L);                                      /* asks 0x18, the file is 0x17 */
    assert(server_store_prove(s,&ex,it,1)==EFS_OK && it[0].verdict==EFS_PROVE_ABSENT);
    /* The ticket's BLAKE3 is not the file's: another object's bytes under this identity. */
    it[0]=prove_item(500,1,0,0x11,other,L);
    assert(server_store_prove(s,&ex,it,1)==EFS_OK && it[0].verdict==EFS_PROVE_ABSENT);
    /* The ticket's fragment length is not the inode's: no file here can be this object. Absent, not error. */
    it[0]=prove_item(500,1,0,0x11,data,L+4096);
    assert(server_store_prove(s,&ex,it,1)==EFS_OK && it[0].verdict==EFS_PROVE_ABSENT);
    /* Only absent or erroring items: no barrier. */
    barriers=r->barriers;it[0]=prove_item(500,9,0,0x1a,data,L);
    assert(server_store_prove(s,&ex,it,1)==EFS_OK && it[0].verdict==EFS_PROVE_ABSENT && r->barriers==barriers);
    /* A retired object: a superseded delete of this identity ran after the authority was read (the mark).
     * The delete here refuses (another digest) and leaves the file, yet the identity is retired: absent, never revived. */
    prove_write(s,500,1,0,0x11,0x11,data,L,p,sizeof(p));
    {struct server_prove_item late=prove_item(500,1,0,0x11,data,L);
     uint8_t wrong[EFS_SUM_SIZE]={0};efs_tls_chunk_gen=0x11;
     (void)server_delete_fragment_if_sum(s,&ex,500,1,0,wrong);efs_tls_chunk_gen=0;
     assert(!access(p,F_OK));
     assert(server_store_prove(s,&ex,&late,1)==EFS_OK && late.verdict==EFS_PROVE_ABSENT);
     late.mark=server_fragment_retire_mark(1,500,1,0); /* read after the retire: the file proves */
     assert(server_store_prove(s,&ex,&late,1)==EFS_OK && late.verdict==EFS_PROVE_PROVEN);}
    /* An unlinked object: the inode is reclaim-fenced on this member although its file is still intact. */
    prove_write(s,501,1,0,0x11,0x11,data,L,p,sizeof(p));
    it[0]=prove_item(501,1,0,0x11,data,L);
    assert(server_store_prove(s,&ex,it,1)==EFS_OK && it[0].verdict==EFS_PROVE_PROVEN);
    pthread_rwlock_wrlock(&fence_mu);
    if(!fence_cap){fence_cap=64;fence_keys=calloc(fence_cap,sizeof(*fence_keys));fence_eids=calloc(fence_cap,sizeof(*fence_eids));}
    assert(fence_insert_locked(ex.id,501));
    pthread_rwlock_unlock(&fence_mu);
    barriers=r->barriers;
    it[0]=prove_item(501,1,0,0x11,data,L);
    assert(!access(p,F_OK));
    assert(server_store_prove(s,&ex,it,1)==EFS_OK && it[0].verdict==EFS_PROVE_ABSENT && r->barriers==barriers);
    pthread_rwlock_wrlock(&fence_mu);fence_remove_locked(ex.id,501);pthread_rwlock_unlock(&fence_mu);
    /* A failed barrier: nothing is proven, the verdict is error and the call says EIO. */
    prove_write(s,500,1,0,0x11,0x11,data,L,p,sizeof(p));
    it[0]=prove_item(500,1,0,0x11,data,L);
    pthread_mutex_lock(&r->mu);int fd=r->fd;r->fd=-1;pthread_mutex_unlock(&r->mu);
    assert(server_store_prove(s,&ex,it,1)==EFS_ERR_IO && it[0].verdict==EFS_PROVE_ERROR);
    pthread_mutex_lock(&r->mu);r->fd=fd;pthread_mutex_unlock(&r->mu);
    /* The root is in error (sticky until restart): later proofs say error too, never proven. */
    it[0]=prove_item(500,1,0,0x11,data,L);
    assert(server_store_prove(s,&ex,it,1)==EFS_ERR_IO && it[0].verdict==EFS_PROVE_ERROR);
    free(other);free(data);free(s);
    server_put_sync_stop(NULL);quiesce(r);close(r->fd);close(r->record_fd);memset(r,0,sizeof(*r));put_sync_state[0]=0;
    char cmd[1200];snprintf(cmd,sizeof(cmd),"rm -rf '%s'",root);assert(!system(cmd));
    puts("store durability: K344 DATA_PROVE proves the exact fragment by the client's identity (missing, flipped, truncated, other generation, other digest, retired, failed barrier) with one barrier PASS");
}

/* I25 / fragment format 2: no legacy reader. A root marked with format 0
 * (payload-only digest tails) or an unmarked root that already holds
 * fragment data is refused at startup; a fresh root is marked format 1. */
static void test_root_format(void)
{
    char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-root-format-XXXXXX");assert(efs_test_mkdtemp(dir));
    struct efsd_server *server=calloc(1,sizeof(*server));assert(server);
    server->storage_path_count=1;strcpy(server->storage_paths[0],dir);
    booting=1;assert(!server_storage_roots_init(server));booting=0;
    assert(server_storage_root_mode(dir)==(int)EFS_STORAGE_ROOT_FORMAT);
    assert(server->fresh_roots==1); /* K340: formatted by this start, the first-write proof may arm */
    server_storage_roots_close(server);
    booting=1;assert(!server_storage_roots_init(server));booting=0;
    assert(server->fresh_roots==0); /* K340: a restart on marked roots takes the stock walk */
    server_storage_roots_close(server);
    /* Rewrite the marker as format 0, with a valid marker digest. */
    char path[1100];snprintf(path,sizeof(path),"%s/.efs-engine",dir);
    uint8_t page[128];int fd=open(path,O_RDWR);assert(fd>=0 && pread(fd,page,128,0)==128);
    page[8]=0;efs_hash(page,96,page+96);assert(pwrite(fd,page,128,0)==128);close(fd);
    assert(server_storage_root_mode(dir)==-1);
    strcpy(server->storage_paths[0],dir);
    booting=1;assert(server_storage_roots_init(server)==EFS_ERR_IO);booting=0;
    assert(server_compute_usage(dir)==UINT64_MAX);
    /* Unmarked root with existing fragment data: format unknown, refused. */
    assert(!unlink(path));
    char data[1100];snprintf(data,sizeof(data),"%s/data",dir);assert(!mkdir(data,0755));
    /* An empty data/ (efsd creates it before marking) is a fresh root. */
    strcpy(server->storage_paths[0],dir);
    booting=1;assert(!server_storage_roots_init(server));booting=0;
    server_storage_roots_close(server);assert(!unlink(path));
    char sub[1200];snprintf(sub,sizeof(sub),"%s/exports",data);assert(!mkdir(sub,0755));
    strcpy(server->storage_paths[0],dir);
    booting=1;assert(server_storage_roots_init(server)==EFS_ERR_IO);booting=0;
    assert(access(path,F_OK)); /* no marker was created */
    assert(!rmdir(sub));assert(!rmdir(data));
    snprintf(path,sizeof(path),"%s/.efs-engine-lock",dir);unlink(path);
    free(server);assert(!rmdir(dir));
}
/* F11: a node's roots are fixed, in order, when they are first marked; a
 * root added, dropped or moved later is refused and nothing is marked. */
static void root_set_init(struct efsd_server *server,const char *const *roots,unsigned n,int want)
{
    server->storage_path_count=n;
    for(unsigned i=0;i<n;i++)strcpy(server->storage_paths[i],roots[i]);
    booting=1;int rc=server_storage_roots_init(server);booting=0;
    assert(want ? rc==EFS_OK : rc==EFS_ERR_IO);
    if(!rc)server_storage_roots_close(server);
}
/* K350: a striped XFS root is recognised from mountinfo alone. */
static void test_xfs_stripe(void)
{
    char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-stripe-XXXXXX");assert(efs_test_mkdtemp(dir));
    char path[EFS_TEST_PATH+16];snprintf(path,sizeof(path),"%s/mountinfo",dir);
    FILE *f=fopen(path,"w");assert(f);
    fputs("1 0 8:1 / /a rw,relatime shared:1 - xfs /dev/a rw,seclabel,inode64,sunit=64,swidth=128,noquota\n"
          "2 0 8:2 / /b rw - xfs /dev/b rw,noalign,inode64,noquota\n"
          "3 0 8:3 / /c rw - xfs /dev/c rw,inode64,noquota\n"
          "4 0 8:4 / /d rw - xfs /dev/d rw,sunit=0,swidth=0\n"
          "5 0 8:5 / /e rw master:1 shared:2 - ext4 /dev/e rw,stripe=16,sunit=64,swidth=128\n"
          /* one device mounted twice: the longest mount point over the root counts */
          "6 0 8:6 / / rw - xfs /dev/f rw,sunit=8,swidth=8\n"
          "7 0 8:6 /sub /f/sub rw - xfs /dev/f rw,sunit=64,swidth=64\n",f);
    assert(!fclose(f));
    unsigned su,sw;
    assert(efs_xfs_stripe(path,makedev(8,1),"/a/store",&su,&sw)==1&&su==32&&sw==64);
    assert(efs_xfs_stripe(path,makedev(8,2),"/b",&su,&sw)==0);
    assert(efs_xfs_stripe(path,makedev(8,3),"/c",&su,&sw)==0);
    assert(efs_xfs_stripe(path,makedev(8,4),"/d",&su,&sw)==0);
    assert(efs_xfs_stripe(path,makedev(8,5),"/e",&su,&sw)==0);
    assert(efs_xfs_stripe(path,makedev(8,6),"/f/sub/store",&su,&sw)==1&&su==32&&sw==32);
    assert(efs_xfs_stripe(path,makedev(8,6),"/f/subother",&su,&sw)==1&&su==4&&sw==4);
    assert(efs_xfs_stripe(path,makedev(9,9),"/a",&su,&sw)==-1);
    assert(!chmod(path,0));
    if(geteuid())assert(efs_xfs_stripe(path,makedev(8,1),"/a",&su,&sw)==-1);
    assert(!unlink(path));
    assert(efs_xfs_stripe(path,makedev(8,1),"/a",&su,&sw)==-1);
    assert(!rmdir(dir));
}

static void test_root_set(void)
{
    char a[EFS_TEST_PATH],b[EFS_TEST_PATH],c[EFS_TEST_PATH],path[1100];
    efs_test_path(a,sizeof(a),"efs-root-set-a-XXXXXX");assert(efs_test_mkdtemp(a));
    efs_test_path(b,sizeof(b),"efs-root-set-b-XXXXXX");assert(efs_test_mkdtemp(b));
    efs_test_path(c,sizeof(c),"efs-root-set-c-XXXXXX");assert(efs_test_mkdtemp(c));
    struct efsd_server *server=calloc(1,sizeof(*server));assert(server);
    const char *ab[]={a,b},*ba[]={b,a},*abc[]={a,b,c},*only_a[]={a};
    root_set_init(server,ab,2,1);
    root_set_init(server,ab,2,1);
    root_set_init(server,abc,3,0);
    snprintf(path,sizeof(path),"%s/.efs-engine",c);assert(access(path,F_OK)); /* not marked */
    root_set_init(server,only_a,1,0);
    root_set_init(server,ba,2,0);
    root_set_init(server,ab,2,1);
    /* A marker without a root set (an earlier build): refused. */
    snprintf(path,sizeof(path),"%s/.efs-engine",b);
    uint8_t page[128];int fd=open(path,O_RDWR);assert(fd>=0 && pread(fd,page,128,0)==128);
    memset(page+32,0,64);efs_hash(page,96,page+96);assert(pwrite(fd,page,128,0)==128);close(fd);
    root_set_init(server,ab,2,0);
    const char *dirs[]={a,b,c};
    for(unsigned i=0;i<3;i++){
        snprintf(path,sizeof(path),"%s/.efs-engine",dirs[i]);unlink(path);
        snprintf(path,sizeof(path),"%s/.efs-engine-lock",dirs[i]);unlink(path);
        assert(!rmdir(dirs[i]));
    }
    free(server);
}
int main(void)
{
    test_clean_verifier_selection();
    /* Files permit nested roots: pinned proof ownership follows longest root. */
    struct efsd_server *routes=calloc(1,sizeof(*routes));assert(routes);
    struct target outer={0},inner={0};strcpy(outer.root,"/storage");strcpy(inner.root,"/storage/nested");
    routes->storage_path_count=2;routes->storage_roots[0]=&outer;routes->storage_roots[1]=&inner;
    assert(target_at(routes,"/storage/nested/data/body")==&inner);
    assert(target_at(routes,"/storage/data/body")==&outer);
    assert(!target_at(routes,"/storage-other/body"));
    routes->storage_roots[0]=&inner;routes->storage_roots[1]=&outer;
    assert(target_at(routes,"/storage/nested/data/body")==&inner);free(routes);
    char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-store-durability-XXXXXX");assert(efs_test_mkdtemp(dir));
    char path[1024];snprintf(path,sizeof(path),"%s/a/b/body",dir);
    uint8_t *data;assert(!posix_memalign((void **)&data,4096,65536));memset(data,0x37,65536);
    uint8_t sum[EFS_FRAG_RECORD_BYTES];memset(sum,0x42,sizeof(sum)); /* opaque record */
    struct shard_io_arg a={.buf=data,.len=4096,.is_write=1,.rec=sum};strcpy(a.path,path);
    struct efsd_server *server=calloc(1,sizeof(*server));assert(server);
    assert(!pthread_mutex_init(&server->lock,NULL));
    server->storage_path_count=1;strcpy(server->storage_paths[0],dir);
    a.s=server;
    /* A configured but unsealed root cannot shorten the ACK barrier: every
     * ancestor up to "/" is synced, one per '/' in the path ($TMPDIR depth). */
    unsigned ancestors=0;for(const char *c=path;*c;c++)ancestors+=*c=='/';
    file_syncs=directory_syncs=0;shard_io_thread(&a);
    assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==ancestors);
    /* An empty parent can disappear between PUTs. A thread-local mkdir
     * hint is not authority that the directory still exists: the observed
     * ENOENT path must recreate it, with the same publication barriers. */
    assert(!unlink(path));
    char missing_parent[1024];snprintf(missing_parent,sizeof(missing_parent),"%s/a/b",dir);
    assert(!rmdir(missing_parent));
    file_syncs=directory_syncs=0;shard_io_thread(&a);
    assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==ancestors);
    {
        uint8_t back[8192];int fd=open(path,O_RDONLY);assert(fd>=0);
        assert(read(fd,back,sizeof(back))==(ssize_t)sizeof(back));assert(!close(fd));
        assert(!memcmp(back,data,4096));
        assert(!memcmp(back+4096,sum,sizeof(sum)));
    }
    /* Real initialized files target, with an initially empty pinned cache. */
    booting=1;assert(!server_storage_roots_init(server));booting=0;
    file_syncs=directory_syncs=0;shard_io_thread(&a);
    assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==3);
    file_syncs=directory_syncs=0;shard_io_thread(&a);
    assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==1);
    /* O_DIRECT is not a barrier: aligned and bounce writes both take the
     * explicit file and directory barriers before the ACK. */
    for(int bounce=0;bounce<2;bounce++) {
        a.buf=data+bounce;
        for(int attempt=0;attempt<2;attempt++) {
            file_syncs=directory_syncs=0;shard_io_thread(&a);
            assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==1 && !sync_opens);
        }
        file_syncs=directory_syncs=0;fail_file=1;shard_io_thread(&a);
        assert(a.result==EFS_ERR_IO && file_syncs==1 && !directory_syncs);fail_file=0;
        file_syncs=directory_syncs=0;fail_directory=1;shard_io_thread(&a);
        assert(a.result==EFS_ERR_IO && file_syncs==1 && directory_syncs==1);fail_directory=0;

        file_syncs=directory_syncs=0;shard_io_thread(&a);
        assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==1);
        file_syncs=directory_syncs=0;interrupt_directory=1;shard_io_thread(&a);
        assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==2);
        file_syncs=directory_syncs=0;fail_directory_close=1;shard_io_thread(&a);
        assert(a.result==EFS_ERR_IO && file_syncs==1 && directory_syncs==1);fail_directory_close=0;
    }
    /* Short TCP worker lifetimes must retire both direct-I/O cache pages.
     * Valgrind sees lost buffers after join if either TLS destructor is absent. */
    for (int i=0;i<32;i++) {
        pthread_t thread;a.buf=data+(i%2);
        file_syncs=directory_syncs=0;
        assert(!pthread_create(&thread,NULL,shard_io_thread,&a));
        assert(!pthread_join(thread,NULL));
        assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==1);
    }
    /* Restart discards runtime hints; first publication reproves ancestry. */
    server_storage_roots_close(server);
    booting=1;assert(!server_storage_roots_init(server));booting=0;
    file_syncs=directory_syncs=0;shard_io_thread(&a);
    assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==3);
    file_syncs=directory_syncs=0;shard_io_thread(&a);
    assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==1);
    /* Failure on an unknown ancestor must not admit any hint. */
    snprintf(a.path,sizeof(a.path),"%s/new/deep/body",dir);
    file_syncs=directory_syncs=0;fail_directory_at=3;shard_io_thread(&a);
    assert(a.result==EFS_ERR_IO && directory_syncs==3);fail_directory_at=0;
    file_syncs=directory_syncs=0;shard_io_thread(&a);
    assert(a.result==EFS_OK && directory_syncs==3);
    file_syncs=directory_syncs=0;shard_io_thread(&a);
    assert(a.result==EFS_OK && directory_syncs==1);
    /* A deleted/recreated directory cannot reuse the pinned inode proof. */
    assert(!unlink(a.path));char sub[1024];snprintf(sub,sizeof(sub),"%s/new/deep",dir);assert(!rmdir(sub));assert(!mkdir(sub,0755));
    file_syncs=directory_syncs=0;shard_io_thread(&a);
    assert(a.result==EFS_OK && directory_syncs==2);
    assert(!unlink(a.path));assert(!rmdir(sub));snprintf(sub,sizeof(sub),"%s/new",dir);assert(!rmdir(sub));
    strcpy(a.path,path);
    /* A textual prefix is not an initialized ancestor; retain all barriers. */
    server->storage_paths[0][strlen(dir)-1]=0;
    file_syncs=directory_syncs=0;shard_io_thread(&a);
    assert(a.result==EFS_OK && file_syncs==1 && directory_syncs==ancestors);
    server_storage_roots_close(server);
    assert(!pthread_mutex_destroy(&server->lock));free(server);
    assert(!unlink(path));snprintf(path,sizeof(path),"%s/a/b",dir);assert(!rmdir(path));
    snprintf(path,sizeof(path),"%s/a",dir);assert(!rmdir(path));snprintf(path,sizeof(path),"%s/.efs-engine",dir);assert(!unlink(path));
    snprintf(path,sizeof(path),"%s/.efs-engine-lock",dir);assert(!unlink(path));
    assert(!rmdir(dir));
    test_xfs_stripe();
    test_root_format();
    test_root_set();
    int async_ran=test_async_durability(data);
    test_startup_abandon(data);
    test_barrier_backoff();
    test_barrier_history();
    test_barrier_history_fail_closed();
    test_failed_barrier_not_named();
    test_recovered_keeps_record_seq();
    test_record_ring_pair();
    test_void_write_fails();
    test_recovery_local(data);
    test_k344_prove();
    if(!async_ran)puts("async durability: SKIP (EFS_STORE_ROOT, else TMPDIR, is not XFS)");
    free(data);
    puts("production PUT durability: O_DIRECT aligned/bounce file and pathname barriers, pinned ancestry, restart/recreation, retries, fault refusal and asynchronous acknowledgement PASS");
    return 0;
}
