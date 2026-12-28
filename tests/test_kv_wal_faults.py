#!/usr/bin/env python3
"""Production WAL: failed writes/syncs cannot ACK later bytes behind damage."""
from pathlib import Path
import os, shlex, subprocess, tempfile
root=Path(__file__).resolve().parents[1]
source=r'''
#include "kv_lsm_internal.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "test_tmpdir.h"
static int write_fail, sync_fail, calls;
static pthread_mutex_t sync_gate=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t sync_cv=PTHREAD_COND_INITIALIZER;
static int sync_pause,sync_entered;
/* The disk under a page cache, for K584: a failed sync leaves its pages readable, clean and not written, so only
 * a new write of them reaches the disk. Off unless an arm sets modelled. */
#define PAGE 4096u
#define PAGES 512u
static int modelled;
static struct disk {ino_t ino;uint64_t len;uint8_t dirty[PAGES],cache[PAGES*PAGE],d[PAGES*PAGE];} disks[8];
static struct disk *disk_of(int fd) {
    struct stat st;assert(!fstat(fd,&st)&&st.st_size<=(off_t)sizeof(disks[0].d));
    for(unsigned i=0;i<8;i++) {
        if(!disks[i].ino)disks[i].ino=st.st_ino;
        if(disks[i].ino==st.st_ino)return &disks[i];
    }
    assert(0);return NULL;
}
static void written(int fd,const void *p,size_t n,off_t off) { /* the descriptor is write-only: keep a copy */
    struct disk *k=disk_of(fd);assert((uint64_t)off+n<=sizeof(k->cache));memcpy(k->cache+off,p,n);
    for(uint64_t at=(uint64_t)off/PAGE;n&&at<=((uint64_t)off+n-1)/PAGE;at++)k->dirty[at]=1;
}
static int model_sync(int fd) {
    struct disk *k=disk_of(fd);
    if(sync_fail){memset(k->dirty,0,sizeof(k->dirty));errno=EIO;return -1;}
    struct stat st;assert(!fstat(fd,&st));
    for(unsigned i=0;i<PAGES;i++)if(k->dirty[i])memcpy(k->d+i*PAGE,k->cache+i*PAGE,PAGE);
    memset(k->dirty,0,sizeof(k->dirty));k->len=(uint64_t)st.st_size;return 0;
}
static int model_truncate(int fd,off_t n) {
    if(modelled){struct disk *k=disk_of(fd);memset(k->cache+n,0,sizeof(k->cache)-(size_t)n);if(k->len>(uint64_t)n){memset(k->d+n,0,k->len-(uint64_t)n);k->len=(uint64_t)n;}}
    return ftruncate(fd,n);
}
static ssize_t fault_pwrite(int fd,const void *p,size_t n,off_t off) {
    if (write_fail && ++calls == 1) return pwrite(fd,p,n>3?3:n,off);
    if (write_fail) {errno=ENOSPC;return -1;}
    if (modelled) written(fd,p,n,off);
    return pwrite(fd,p,n,off);
}
static int fault_sync(int fd) {
 pthread_mutex_lock(&sync_gate);sync_entered++;pthread_cond_broadcast(&sync_cv);
 while(sync_pause)pthread_cond_wait(&sync_cv,&sync_gate);
 pthread_mutex_unlock(&sync_gate);
 if(modelled)return model_sync(fd);
 if(sync_fail){errno=EIO;return -1;}return fdatasync(fd);
}
#ifdef __linux__
static int allocation_fail, allocation_calls;
static int fault_fallocate(int fd,int mode,off_t start,off_t len) {
    allocation_calls++;
    if(allocation_fail){errno=allocation_fail;return -1;}
    return fallocate(fd,mode,start,len);
}
#define fallocate fault_fallocate
#endif
#define pwrite fault_pwrite
#define fdatasync fault_sync
#define ftruncate model_truncate
#include "kv_wal.c"
#undef ftruncate
#undef pwrite
#ifdef __linux__
#undef fallocate
#endif
#undef fdatasync
static unsigned mask;
static uint8_t order[64];static unsigned norder;
static int count_record(void *u,uint8_t op,const uint8_t *k,uint32_t kl,const uint8_t *v,uint32_t vl) {
    (void)op;(void)k;(void)kl;(void)v;(void)vl;(*(unsigned*)u)++;return EFS_OK;
}
static int record(void *u,uint8_t op,const uint8_t *k,uint32_t kl,const uint8_t *v,uint32_t vl) {
    (void)u;(void)op;(void)v;(void)vl;assert(kl==1);mask|=1u<<(*k-'A');if(norder<sizeof(order))order[norder++]=*k;return EFS_OK;
}
struct store {char dir[EFS_TEST_PATH];char wal[EFS_TEST_PATH+32];};
static void store_new(struct store *s) {
    efs_test_path(s->dir,sizeof(s->dir),"efs-wal-XXXXXX");assert(efs_test_mkdtemp(s->dir));
    snprintf(s->wal,sizeof(s->wal),"%s/wal.1",s->dir);
}
static void store_gone(struct store *s) {
    for(unsigned i=0;i<16;i++){char p[EFS_TEST_PATH+32];snprintf(p,sizeof(p),"%s/wal.%u",s->dir,i);unlink(p);}
    assert(!rmdir(s->dir));
}
static struct kv_wal *open_wal(struct store *s,int (*cb)(void*,uint8_t,const uint8_t*,uint32_t,const uint8_t*,uint32_t),void *u) {
    struct kv_wal *w=NULL;mask=0;norder=0;assert(!kv_wal_open(s->dir,EFS_KV_LSM_SYNC,1u<<20,cb,u,&w));return w;
}
static int replay_fails(struct store *s) {
    struct kv_wal *w=NULL;mask=0;norder=0;return kv_wal_open(s->dir,EFS_KV_LSM_SYNC,1u<<20,record,NULL,&w);
}
static void reservation(void) {
    struct store s;store_new(&s);
    struct kv_wal *w;uint64_t seq;char val[1024];memset(val,0x5a,sizeof(val));
    struct efs_kv_item item={EFS_KV_PUT,(const uint8_t*)"X",1,(const uint8_t*)val,sizeof(val)};
    unsigned count=0;w=open_wal(&s,count_record,&count);assert(!kv_wal_hold(w,1));
#ifdef __linux__
    allocation_calls=0;
#endif
    for(unsigned i=0;i<1500;i++)assert(!kv_wal_append(w,&item,1,&seq));
#ifdef __linux__
    assert(!allocation_calls); /* an append never allocates, past the reservation included */
#endif
    assert(!kv_wal_hold(w,0));kv_wal_close(w);
    w=open_wal(&s,count_record,&count);assert(count==1500);
    struct stat st;assert(!stat(s.wal,&st)&&(uint64_t)st.st_size>=w->bytes);
    /* 1.5 MiB: the open before this one wrote it all back, in more than one write. */
    kv_wal_close(w);count=0;w=open_wal(&s,count_record,&count);assert(count==1500);
    kv_wal_close(w);store_gone(&s);
}

static void run(int sync_error) {
    struct store s;store_new(&s);
    struct kv_wal *w;uint64_t seq;
    struct efs_kv_item item={EFS_KV_PUT,(const uint8_t*)"A",1,(const uint8_t*)"a",1};
    w=open_wal(&s,record,NULL);
    assert(kv_wal_append(w,&item,1,&seq)==EFS_OK);
    write_fail=!sync_error;sync_fail=sync_error;calls=0;item.key=(const uint8_t*)"B";
    assert(kv_wal_append(w,&item,1,&seq)==EFS_ERR_IO);
    write_fail=sync_fail=0;item.key=(const uint8_t*)"C";
    assert(kv_wal_append(w,&item,1,&seq)==EFS_ERR_IO && seq==0);
    assert(kv_wal_hold(w,1)==EFS_ERR_IO);
    assert(kv_wal_prepare_next(w)==EFS_ERR_IO && kv_wal_switch(w,UINT64_MAX)==EFS_ERR_IO);
    assert(kv_wal_drop_old(w)==EFS_ERR_IO);
    kv_wal_close(w);
    w=open_wal(&s,record,NULL);
    assert(mask&1);assert(!(mask&4)); /* B's failed sync may or may not persist. */
    assert(kv_wal_append(w,&item,1,&seq)==EFS_OK);kv_wal_close(w);
    w=open_wal(&s,record,NULL);assert((mask&5)==5);kv_wal_close(w);
    store_gone(&s);
}
static void allocation_fallback(void) {
#ifdef __linux__
    int errors[]={EOPNOTSUPP,ENOSPC};
    for(unsigned i=0;i<sizeof(errors)/sizeof(errors[0]);i++) {
        struct store s;store_new(&s);
        struct kv_wal *w;uint64_t seq;
        struct efs_kv_item item={EFS_KV_PUT,(const uint8_t*)"A",1,(const uint8_t*)"a",1};
        allocation_fail=errors[i];allocation_calls=0;
        unsigned count=0;w=open_wal(&s,count_record,&count);
        assert(allocation_calls==1);
        assert(kv_wal_append(w,&item,1,&seq)==EFS_OK);
        assert(kv_wal_append(w,&item,1,&seq)==EFS_OK && allocation_calls==1);
        kv_wal_close(w);
        w=open_wal(&s,count_record,&count);assert(count==2);
        allocation_fail=0;kv_wal_close(w);store_gone(&s);
    }
#endif
}
static uint64_t put(struct kv_wal *w,const char *key) {
    uint64_t seq;struct efs_kv_item item={EFS_KV_PUT,(const uint8_t*)key,1,(const uint8_t*)"v",1};
    assert(!kv_wal_append(w,&item,1,&seq));return seq;
}
static void expect_order(const char *keys) {assert(norder==strlen(keys)&&!memcmp(order,keys,norder));}
static int gone(struct store *s,unsigned no) {
    char p[EFS_TEST_PATH+32];snprintf(p,sizeof(p),"%s/wal.%u",s->dir,no);return access(p,F_OK)!=0;
}
/* A flush's switch and removal, and what a reopen does with each state a crash can leave. */
static void rotation(void) {
    struct store s;store_new(&s);
    struct kv_wal *w=open_wal(&s,record,NULL);
    put(w,"A");uint64_t h=put(w,"B");
    assert(kv_wal_switch(w,h)==EFS_ERR_BUSY); /* no next file yet */
    assert(!kv_wal_prepare_next(w) && !kv_wal_prepare_next(w) && !gone(&s,2));
    assert(kv_wal_switch(w,h-1)==EFS_ERR_BUSY); /* a record is logged and not applied */
    assert(!kv_wal_switch(w,h));
    put(w,"C");
    assert(!kv_wal_prepare_next(w) && kv_wal_switch(w,UINT64_MAX)==EFS_OK); /* old file already synced */
    put(w,"D");
    kv_wal_close(w);
    /* Crash before the removal: every file replays, in order. A prepared empty file is dropped. */
    w=open_wal(&s,record,NULL);expect_order("ABCD");
    put(w,"E");assert(!kv_wal_prepare_next(w));kv_wal_close(w);
    w=open_wal(&s,record,NULL);expect_order("ABCDE");assert(gone(&s,4));
    assert(!kv_wal_prepare_next(w) && !kv_wal_switch(w,0) && !kv_wal_drop_old(w));
    assert(gone(&s,1)&&gone(&s,2)&&gone(&s,3)&&!gone(&s,4));
    put(w,"F");kv_wal_close(w);
    w=open_wal(&s,record,NULL);expect_order("F");kv_wal_close(w);
    store_gone(&s);
}
/* Power loss: the older file loses records while the newer one keeps its own. Nothing of the newer file may
 * be replayed, whether the older one was cut inside a record or at a record boundary. */
static void prefix_rule(void) {
    for(unsigned torn=0;torn<2;torn++) {
        struct store s;store_new(&s);
        struct kv_wal *w=open_wal(&s,record,NULL);
        assert(!kv_wal_hold(w,1));
        put(w,"A");uint64_t first=w->bytes;put(w,"B");uint64_t end=w->bytes;
        assert(!kv_wal_prepare_next(w) && !kv_wal_switch(w,UINT64_MAX));
        put(w,"C");kv_wal_close(w);
        assert(!truncate(s.wal,(off_t)(torn?end-1:first)));
        w=open_wal(&s,record,NULL);expect_order("A");assert(gone(&s,2));
        put(w,"D");kv_wal_close(w);
        w=open_wal(&s,record,NULL);expect_order("AD");kv_wal_close(w);
        store_gone(&s);
    }
}
/* A barrier covers the older file before the newer one. */
static void two_file_sync(void) {
    struct store s;store_new(&s);
    struct kv_wal *w=open_wal(&s,record,NULL);
    assert(!kv_wal_hold(w,1));put(w,"A");
    assert(!kv_wal_prepare_next(w) && !kv_wal_switch(w,UINT64_MAX));
    put(w,"B");
    pthread_mutex_lock(&sync_gate);sync_entered=0;pthread_mutex_unlock(&sync_gate);
    assert(!kv_wal_sync_now(w) && w->synced==2 && sync_entered==2);
    assert(!kv_wal_hold(w,0));kv_wal_close(w);store_gone(&s);
}
static void malformed_batch(void) {
    struct store s;store_new(&s);
    {struct kv_wal *w=open_wal(&s,record,NULL);kv_wal_close(w);}
    assert(!truncate(s.wal,20));int fd=open(s.wal,O_RDWR|O_APPEND);assert(fd>=0);
    uint8_t bytes[24]={0};
    efs_store_le32(bytes+4,16);efs_store_le32(bytes+8,2);
    bytes[12]=KV_OP_PUT;efs_store_le32(bytes+13,1);efs_store_le32(bytes+17,1);
    bytes[21]='A';bytes[22]='a';bytes[23]=KV_OP_PUT;
    efs_store_le32(bytes,efs_crc32(bytes+8,16));
    assert(write(fd,bytes,sizeof(bytes))==sizeof(bytes));close(fd);
    assert(replay_fails(&s)==EFS_ERR_PROTO && mask==0);
    fd=open(s.wal,O_RDONLY);assert(fd>=0);assert(lseek(fd,0,SEEK_END)==44);close(fd);store_gone(&s);
}
static void interior_damage(void) {
    for(unsigned gap=0;gap<2;gap++) {
        struct store s;store_new(&s);int fd;
        struct kv_wal *w;uint64_t seq;
        struct efs_kv_item item={EFS_KV_PUT,(const uint8_t*)"A",1,(const uint8_t*)"a",1};
        w=open_wal(&s,record,NULL);
        assert(kv_wal_append(w,&item,1,&seq)==EFS_OK);uint64_t first=w->bytes;
        item.key=(const uint8_t*)"B";assert(kv_wal_append(w,&item,1,&seq)==EFS_OK);
        uint64_t end=w->bytes;kv_wal_close(w);
        fd=open(s.wal,O_RDWR);assert(fd>=0);
        if(gap) {
            uint8_t b[64];assert(end-first<sizeof(b));assert(pread(fd,b,end-first,first)==(ssize_t)(end-first));
            uint8_t zero[8]={0};assert(pwrite(fd,zero,8,first)==8);
            assert(pwrite(fd,b,end-first,first+8)==(ssize_t)(end-first));
        } else {
            uint8_t bad;assert(pread(fd,&bad,1,20)==1);bad^=1;assert(pwrite(fd,&bad,1,20)==1);
        }
        assert(!fdatasync(fd));struct stat before,after;assert(!fstat(fd,&before));close(fd);
        assert(replay_fails(&s)==EFS_ERR_PROTO);
        assert(!stat(s.wal,&after) && before.st_size==after.st_size);
        fd=open(s.wal,O_RDONLY);assert(fd>=0);uint8_t key;
        /* B's key is the penultimate byte of its complete frame. */
        assert(pread(fd,&key,1,(off_t)end+(gap?8:0)-2)==1 && key=='B');close(fd);store_gone(&s);
    }
}
struct prefix_job {struct kv_wal *w;uint64_t prefix;int rc;};
static void *flush_prefix(void *p){struct prefix_job *j=p;j->rc=kv_wal_sync_prefix(j->w,j->prefix);return NULL;}
static void detached_prefix(void) {
 struct store s;store_new(&s);
 struct kv_wal *w=open_wal(&s,record,NULL);uint64_t seq,prefix;
 struct efs_kv_item item={EFS_KV_PUT,(const uint8_t*)"P",1,(const uint8_t*)"V",1};
 assert(!kv_wal_hold(w,1));assert(!kv_wal_hold(w,1));
 assert(kv_wal_detach(w,&prefix)==EFS_ERR_BUSY && w->hold==2);
 assert(!kv_wal_hold(w,0));assert(!kv_wal_append(w,&item,1,&seq));
 assert(!kv_wal_detach(w,&prefix)&&prefix==1&&!w->hold&&!w->synced);
 int covered=7;assert(!kv_wal_sync_covered(w,prefix,&covered)&&!covered);
 pthread_mutex_lock(&sync_gate);sync_pause=1;sync_entered=0;pthread_mutex_unlock(&sync_gate);
 struct prefix_job job={w,prefix,0};pthread_t thread;assert(!pthread_create(&thread,NULL,flush_prefix,&job));
 pthread_mutex_lock(&sync_gate);while(!sync_entered)pthread_cond_wait(&sync_cv,&sync_gate);pthread_mutex_unlock(&sync_gate);
 /* New held records arrive during the older fsync. They are not its proof. */
 assert(!kv_wal_hold(w,1));assert(!kv_wal_append(w,&item,1,&seq)&&seq==2);
 pthread_mutex_lock(&sync_gate);sync_pause=0;pthread_cond_broadcast(&sync_cv);pthread_mutex_unlock(&sync_gate);
 pthread_join(thread,NULL);assert(!job.rc&&w->synced==1&&w->appended==2);
 assert(!kv_wal_detach(w,&prefix)&&prefix==2);assert(!kv_wal_sync_prefix(w,prefix)&&w->synced==2);
 assert(kv_wal_sync_prefix(w,3)==EFS_ERR_INVAL);
 /* Two detached cycles arriving before a barrier share its physical sync,
  * while the worker still publishes only each captured cursor separately. */
 assert(!kv_wal_hold(w,1));assert(!kv_wal_append(w,&item,1,&seq));uint64_t first_prefix;
 assert(!kv_wal_detach(w,&first_prefix));
 assert(!kv_wal_hold(w,1));assert(!kv_wal_append(w,&item,1,&seq));assert(!kv_wal_detach(w,&prefix));
 unsigned sync_before=(unsigned)sync_entered;
 assert(!kv_wal_sync_prefix(w,first_prefix)&&w->synced==prefix);
 assert(!kv_wal_sync_covered(w,prefix,&covered)&&covered);
 assert(kv_wal_sync_covered(w,prefix+1,&covered)==EFS_ERR_INVAL&&!covered);
 assert(!kv_wal_sync_prefix(w,prefix)&&(unsigned)sync_entered==sync_before+1);
 assert(!kv_wal_hold(w,1));assert(!kv_wal_append(w,&item,1,&seq));assert(!kv_wal_detach(w,&prefix));
 sync_fail=1;assert(kv_wal_sync_prefix(w,prefix)==EFS_ERR_IO && w->synced==4);sync_fail=0;
 assert(kv_wal_sync_prefix(w,prefix)==EFS_ERR_IO);
 assert(kv_wal_sync_covered(w,first_prefix,&covered)==EFS_ERR_IO&&!covered);
 kv_wal_close(w);store_gone(&s);
}
/* A detached barrier in flight across the switch proves its own prefix only: the old file stays open for it and
 * a record appended to the new file meanwhile is not claimed. */
static void detached_across_switch(void) {
    struct store s;store_new(&s);
    struct kv_wal *w=open_wal(&s,record,NULL);uint64_t prefix;
    assert(!kv_wal_hold(w,1));put(w,"A");assert(!kv_wal_detach(w,&prefix)&&prefix==1);
    pthread_mutex_lock(&sync_gate);sync_pause=1;sync_entered=0;pthread_mutex_unlock(&sync_gate);
    struct prefix_job job={w,prefix,0};pthread_t thread;assert(!pthread_create(&thread,NULL,flush_prefix,&job));
    pthread_mutex_lock(&sync_gate);while(!sync_entered)pthread_cond_wait(&sync_cv,&sync_gate);pthread_mutex_unlock(&sync_gate);
    assert(!kv_wal_prepare_next(w) && !kv_wal_switch(w,prefix));
    assert(!kv_wal_hold(w,1));put(w,"B");
    pthread_mutex_lock(&sync_gate);sync_pause=0;pthread_cond_broadcast(&sync_cv);pthread_mutex_unlock(&sync_gate);
    pthread_join(thread,NULL);assert(!job.rc&&w->synced==1&&w->appended==2);
    assert(!kv_wal_sync_prefix(w,2)&&w->synced==2);
    assert(!kv_wal_hold(w,0));kv_wal_close(w);
    w=open_wal(&s,record,NULL);expect_order("AB");kv_wal_close(w);store_gone(&s);
}
/* K584. */
static int bad;
static void check(int ok,const char *arm,const char *what) {
    if(!ok){fprintf(stderr,"FAIL %s: %s\n",arm,what);bad++;}
}
static struct kv_wal *open_plain(struct store *s) {
    struct kv_wal *w=NULL;mask=0;norder=0;
    int rc=kv_wal_open(s->dir,EFS_KV_LSM_SYNC,0,record,NULL,&w);
    return rc?NULL:w;
}
static void power_cut(struct store *s) {
    for(unsigned no=1;no<4;no++) {
        char p[EFS_TEST_PATH+32];snprintf(p,sizeof(p),"%s/wal.%u",s->dir,no);
        int fd=open(p,O_RDWR);if(fd<0)continue;
        struct disk *k=disk_of(fd);
        assert(!ftruncate(fd,0));assert(pwrite(fd,k->d,k->len,0)==(ssize_t)k->len);close(fd);
    }
}
/* A sync fails, the process restarts without a reboot, more rows are synced, then the power goes. B is larger
 * than 64 KiB, so a rewrite that stops early shows, and one of its pages is one no later append writes again. */
static void unsynced_then_cut(const char *arm,int before,int switched,int filled) {
    struct store s;store_new(&s);memset(disks,0,sizeof(disks));modelled=1;
    static uint8_t big[20*PAGE+512];memset(big,0x5a,sizeof(big));
    struct efs_kv_item b={EFS_KV_PUT,(const uint8_t*)"B",1,big,sizeof(big)};uint64_t seq;
    struct kv_wal *w=open_plain(&s);assert(w);
    if(before)put(w,"A");
    /* Synced rows that put B across the end of the first write-back block of the open. */
    struct efs_kv_item fill={EFS_KV_PUT,(const uint8_t*)"F",1,big,sizeof(big)};
    for(int i=0;i<(filled?12:0);i++)assert(!kv_wal_append(w,&fill,1,&seq));
    assert(!filled||(w->bytes<(1u<<20)&&w->bytes+sizeof(big)>(1u<<20)));
    sync_fail=1;assert(kv_wal_append(w,&b,1,&seq)==EFS_ERR_IO);sync_fail=0;kv_wal_close(w);
    w=open_plain(&s);assert(w&&(mask&2)); /* read back from the cache */
    if(switched)assert(!kv_wal_prepare_next(w)&&!kv_wal_switch(w,UINT64_MAX));
    put(w,"C");put(w,"D");kv_wal_close(w);
    power_cut(&s);
    w=open_plain(&s);
    check(w!=NULL,arm,"the store opens");
    check(w&&(mask&12)==12,arm,"C and D, synced and acknowledged, are there");
    check(!before||(w&&(mask&1)),arm,"A is there");
    kv_wal_close(w);modelled=0;store_gone(&s);
}
/* The open itself cannot write or sync what it read: refused, and no file removed. */
static void open_cannot_persist(void) {
    for(unsigned fail=0;fail<2;fail++) {
        struct store s;store_new(&s);
        struct kv_wal *w=open_plain(&s);assert(w);put(w,"A");
        assert(!kv_wal_prepare_next(w));kv_wal_close(w); /* an empty part the open would remove */
        sync_fail=(int)fail;write_fail=(int)!fail;calls=1;
        check(!open_plain(&s),fail?"the open's sync fails":"the open's write fails","refused");
        sync_fail=write_fail=0;
        check(!gone(&s,1)&&!gone(&s,2),"a refused open","both parts are still there");
        w=open_plain(&s);check(w&&(mask&1),"after it","A replays");
        kv_wal_close(w);store_gone(&s);
    }
}
/* A torn tail is cut only after what is kept is durable: with the sync failing, the file keeps its size. */
static void cut_after_sync(void) {
    struct store s;store_new(&s);
    struct kv_wal *w=open_plain(&s);assert(w);put(w,"A");kv_wal_close(w);
    struct stat st;assert(!stat(s.wal,&st));
    const off_t size=st.st_size+4096;assert(!truncate(s.wal,size));
    sync_fail=1;check(!open_plain(&s),"a torn tail, the sync fails","refused");sync_fail=0;
    check(!stat(s.wal,&st)&&st.st_size==size,"a torn tail, the sync fails","nothing cut");
    w=open_plain(&s);check(w&&(mask&1),"a torn tail","A replays");
    check(!stat(s.wal,&st)&&st.st_size<size,"a torn tail","cut once the log is durable");
    kv_wal_close(w);store_gone(&s);
}
int main(void){run(0);run(1);malformed_batch();interior_damage();reservation();allocation_fallback();detached_prefix();rotation();prefix_rule();two_file_sync();detached_across_switch();
unsynced_then_cut("switched without an append",1,1,0);
unsynced_then_cut("appended after it",1,0,0);
unsynced_then_cut("the header's own sync failed",0,0,0);
unsynced_then_cut("across the first write-back block",1,0,1);
open_cannot_persist();
cut_after_sync();
if(bad)return 1;
puts("WAL sticky failures and reopen recovery PASS");}
'''
with tempfile.TemporaryDirectory(prefix='efs-wal-faults-') as directory:
    p=Path(directory)/'test.c';p.write_text(source)
    command=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-pthread','-DBLAKE3_USE_NEON=0','-DBLAKE3_NO_SSE2','-DBLAKE3_NO_SSE41','-DBLAKE3_NO_AVX2','-DBLAKE3_NO_AVX512','-I'+str(root/'include'),'-I'+str(root/'tests'),'-I'+str(root/'src/kv'),'-I'+str(root/'deps/blake3')]
    command+=shlex.split(os.environ.get('WAL_TEST_CFLAGS',''))
    command += [str(p),str(root/'src/common/checksum.c'),str(root/'deps/blake3/blake3.c'),str(root/'deps/blake3/blake3_dispatch.c'),str(root/'deps/blake3/blake3_portable.c'),'-o',str(p.with_suffix(''))]
    subprocess.run(command,check=True);subprocess.run([str(p.with_suffix(''))],check=True)
