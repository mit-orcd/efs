#!/usr/bin/env python3
"""K584: an open writes the replayed Raft log again, so records a restart read from the page cache are on disk."""
from sanitize_env import cflags, libefs  # K416: the libefs.a this harness links
from pathlib import Path
import os,shlex,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[1]
# The disk under a page cache (the model of tests/test_kv_wal_faults.py): a failed sync leaves its pages readable,
# clean and not written, so only a new write of them reaches the disk. The file is the cache.
model_h=r'''
#include <sys/types.h>
#include <sys/stat.h>
#include <unistd.h>
ssize_t model_pwrite(int,const void*,size_t,off_t);
int model_fdatasync(int),model_fsync(int),model_ftruncate(int,off_t);
ssize_t model_pread(int,void*,size_t,off_t);
#define pread model_pread
#define pwrite model_pwrite
#define fdatasync model_fdatasync
#define fsync model_fsync
#define ftruncate model_ftruncate
'''
code=r'''
#include "efs/raft.h"
#include "efs/raft_disk.h"
#include "raft_disk_internal.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "test_tmpdir.h"
#define PAGE 4096u
#define PAGES 1024u
static int write_fail,write_fail_once,sync_fail,dir_fail,drop_page=-1,bad;
static struct disk {ino_t ino;uint64_t len;uint8_t dirty[PAGES],d[PAGES*PAGE];} disks[2];
static struct disk *disk_of(int fd) {
    struct stat st;assert(!fstat(fd,&st)&&st.st_size<=(off_t)sizeof(disks[0].d));
    if(!S_ISREG(st.st_mode))return NULL;
    for(unsigned i=0;i<2;i++) {
        if(!disks[i].ino)disks[i].ino=st.st_ino;
        if(disks[i].ino==st.st_ino)return &disks[i];
    }
    assert(0);return NULL;
}
ssize_t model_pwrite(int fd,const void *p,size_t n,off_t off) {
    if(write_fail||write_fail_once){write_fail_once=0;errno=ENOSPC;return -1;}
    ssize_t w=pwrite(fd,p,n,off);
    struct disk *k=disk_of(fd);
    for(uint64_t at=(uint64_t)off/PAGE;w>0&&at<=((uint64_t)off+(uint64_t)w-1)/PAGE;at++){assert(at<PAGES);k->dirty[at]=1;}
    return w;
}
int model_fdatasync(int fd) {
    struct disk *k=disk_of(fd);if(!k)return 0;
    if(sync_fail){memset(k->dirty,0,sizeof(k->dirty));errno=EIO;return -1;}
    struct stat st;assert(!fstat(fd,&st));
    for(unsigned i=0;i<PAGES;i++)if(k->dirty[i]){ssize_t got=pread(fd,k->d+i*PAGE,PAGE,(off_t)i*PAGE);assert(got>=0);}
    memset(k->dirty,0,sizeof(k->dirty));k->len=(uint64_t)st.st_size;return 0;
}
int model_fsync(int fd) {
    struct stat st;assert(!fstat(fd,&st));
    if(!S_ISREG(st.st_mode)&&dir_fail){errno=EIO;return -1;}
    return model_fdatasync(fd);
}
/* Memory pressure: once replay has read page drop_page, the cache forgets it and the next read is the drive's. */
ssize_t model_pread(int fd,void *p,size_t n,off_t off) {
    ssize_t got=pread(fd,p,n,off);
    struct disk *k=disk_of(fd);
    if(drop_page>=0&&got>0&&off<=(off_t)drop_page*PAGE&&off+got>=(off_t)(drop_page+1)*PAGE) {
        assert(!k->dirty[drop_page]);
        assert(pwrite(fd,k->d+drop_page*PAGE,PAGE,(off_t)drop_page*PAGE)==PAGE);drop_page=-1;
    }
    return got;
}
int model_ftruncate(int fd,off_t n) {
    struct disk *k=disk_of(fd);
    if((uint64_t)n<k->len){memset(k->d+n,0,k->len-(uint64_t)n);k->len=(uint64_t)n;}
    return ftruncate(fd,n);
}
static char dir[EFS_TEST_PATH],path[EFS_TEST_PATH+16];
static void power_cut(void) {
    int fd=open(path,O_RDWR);assert(fd>=0);struct disk *k=disk_of(fd);
    assert(!ftruncate(fd,0));assert(pwrite(fd,k->d,k->len,0)==(ssize_t)k->len);close(fd);
}
static void check(int ok,const char *arm,const char *what) {
    if(!ok){fprintf(stderr,"FAIL %s: %s\n",arm,what);bad++;}
}
static struct efs_raft_disk *d;
static struct efs_raft_store *open_log(void) {
    d=efs_raft_disk_open(dir,EFS_RAFT_DISK_SYNC);
    return d?efs_raft_disk_group(d,0):NULL;
}
static void new_log(void) {
    efs_test_path(dir,sizeof(dir),"efs-k584-XXXXXX");assert(efs_test_mkdtemp(dir));
    snprintf(path,sizeof(path),"%s/raft.log",dir);memset(disks,0,sizeof(disks));
}
static void gone(void){assert(!unlink(path)&&!rmdir(dir));}
static uint8_t body[100*PAGE];
static int has(struct efs_raft_store *s,uint64_t i) {
    static uint8_t b[sizeof(body)];uint32_t n=sizeof(b);uint64_t term=0;
    return s&&!s->get(s,i,&term,b,&n)&&n==sizeof(body)&&!memcmp(b,body,n)&&term==1;
}
static int put(struct efs_raft_store *s,uint64_t i){return s->append(s,i,1,body,sizeof(body));}
static int voted(struct efs_raft_store *s) {
    uint64_t term=0;int32_t vote=-1;return s&&!s->load_hard(s,&term,&vote)&&term==7&&vote==2;
}
/* A batch over several pages whose sync fails, a restart without a reboot, more synced records, a power cut. */
static void failed_sync_then_cut(int drop) {
    const char *arm=drop?"failed sync, restart, a page dropped after replay read it, cut":"failed sync, restart, cut";new_log();
    struct efs_raft_store *s=open_log();assert(s&&!put(s,1));
    assert(!s->batch_begin(s));
    for(uint64_t i=2;i<=4;i++)assert(!put(s,i));
    sync_fail=1;assert(s->batch_end(s)!=EFS_OK);sync_fail=0;efs_raft_disk_close(d);
    drop_page=drop?250:-1; /* inside entry 3, which the failed sync never wrote */
    s=open_log();assert(s&&has(s,4)&&drop_page<0); /* read back from the cache */
    assert(!put(s,5)&&!s->save_hard(s,7,2));efs_raft_disk_close(d);
    power_cut();
    s=open_log();
    check(s!=NULL,arm,"the log opens");
    for(uint64_t i=1;i<=5;i++)check(has(s,i),arm,"an entry that was there before the cut, up to the synced one");
    check(voted(s),arm,"the vote, synced and acknowledged");
    if(s)efs_raft_disk_close(d);
    gone();
}
/* No error at all: written, the process ends before the sync, the same entries are offered again and acknowledged
 * without a write, then a power cut. */
static void unsynced_exit_then_cut(void) {
    const char *arm="exit before the sync, cut";new_log();
    struct efs_raft_store *s=open_log();assert(s&&!put(s,1));
    assert(!s->batch_begin(s)&&!put(s,2)&&!put(s,3)&&!s->save_hard(s,7,2));
    efs_raft_disk_close(d);assert(!raft_log_defer_end(NULL));
    s=open_log();
    assert(s&&!s->batch_begin(s));assert(has(s,2)&&has(s,3)); /* a follower that has them writes nothing */
    assert(!s->batch_end(s));efs_raft_disk_close(d);
    power_cut();
    s=open_log();
    check(has(s,2)&&has(s,3),arm,"the acknowledged entries");
    check(voted(s),arm,"the vote");
    if(s)efs_raft_disk_close(d);
    gone();
}
/* The vote alone: its sync fails, the restart reads it from the cache and so does not cast it again, later records
 * are synced, power cut. The failing batch ends with a large entry, so no later append touches the vote's page. */
static void vote_then_cut(void) {
    const char *arm="vote's sync fails, restart, cut";new_log();
    struct efs_raft_store *s=open_log();assert(s&&!put(s,1));
    assert(!s->batch_begin(s)&&!s->save_hard(s,7,2)&&!put(s,2));
    sync_fail=1;assert(s->batch_end(s)!=EFS_OK);sync_fail=0;efs_raft_disk_close(d);
    s=open_log();assert(s&&voted(s)&&!put(s,3));efs_raft_disk_close(d);
    power_cut();
    s=open_log();
    check(voted(s),arm,"the vote the member still held");
    check(has(s,3),arm,"the entry synced after the restart");
    if(s)efs_raft_disk_close(d);
    gone();
}
/* The open cannot write or sync what it read, or sync the directory: refused, the tail not cut. */
static void open_cannot_persist(void) {
    new_log();
    struct efs_raft_store *s=open_log();assert(s&&!put(s,1));efs_raft_disk_close(d);
    static const char *const arms[]={"the open's write fails","the open's sync fails","the open's directory sync fails"};
    for(int fail=0;fail<3;fail++) {
        const char *arm=arms[fail];
        int fd=open(path,O_RDWR);assert(fd>=0);struct stat before,after;assert(!fstat(fd,&before));
        assert(!ftruncate(fd,before.st_size+PAGE));assert(!fstat(fd,&before));close(fd); /* a zero tail to cut */
        write_fail=fail==0;sync_fail=fail==1;dir_fail=fail==2;
        s=open_log();check(!s,arm,"refused");
        if(s)efs_raft_disk_close(d);
        write_fail=sync_fail=dir_fail=0;
        assert(!stat(path,&after));check(after.st_size==before.st_size,arm,"the file's size unchanged");
        s=open_log();check(has(s,1),arm,"the next open has the entry");
        if(s)efs_raft_disk_close(d);
    }
    gone();
}
/* The directory of a log the open creates cannot be synced. */
static void new_log_dir_sync_fails(void) {
    new_log();dir_fail=1;
    struct efs_raft_store *s=open_log();check(!s,"new log, the directory sync fails","refused");
    if(s)efs_raft_disk_close(d);
    dir_fail=0;gone();
}
/* One write fails, that of a full block; the later ones succeed. */
static void full_block_write_fails(void) {
    const char *arm="one full block's write fails";new_log();
    struct efs_raft_store *s=open_log();assert(s);
    for(uint64_t i=1;i<=3;i++)assert(!put(s,i));
    efs_raft_disk_close(d);
    write_fail_once=1;s=open_log();check(!s&&!write_fail_once,arm,"refused");
    if(s)efs_raft_disk_close(d);
    write_fail_once=0;gone();
}
int main(void) {
    memset(body,0x5a,sizeof(body));
    failed_sync_then_cut(0);
    failed_sync_then_cut(1);
    unsynced_exit_then_cut();
    vote_then_cut();
    open_cannot_persist();
    new_log_dir_sync_fails();
    full_block_write_fails();
    if(bad)return 1;
    puts("Raft log replay durability PASS");return 0;
}
'''
cc=shlex.split(os.environ.get('CC','cc'))
with tempfile.TemporaryDirectory(prefix='efs-k584-') as td:
    p=Path(td);(p/'test.c').write_text(code);(p/'model.h').write_text(model_h)
    flags=['-std=gnu11','-D_GNU_SOURCE','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),
           '-I'+str(root/'src/raft'),'-I'+str(root/'src/common'),'-I'+str(root/'tests')]+cflags()
    objects=[]
    for name in ('raft_log','raft_disk'): # these two replace the library's, with the model under them
        objects.append(str(p/(name+'.o')))
        subprocess.run(cc+flags+['-include',str(p/'model.h'),'-c',str(root/'src/raft'/(name+'.c')),'-o',objects[-1]],check=True)
    subprocess.run(cc+flags+[str(p/'test.c')]+objects+[libefs(),'-lm','-o',str(p/'test')],check=True)
    r=subprocess.run([str(p/'test')],timeout=60,stderr=subprocess.PIPE,text=True)
    sys.stderr.write(r.stderr)
    if r.returncode:sys.exit(r.returncode)
    for step in ('write','sync','directory sync'): # a refusal names the file, the step and errno
        assert any('raft-log: open refused: ' in l and '/raft.log: %s failed (errno '%step in l for l in r.stderr.splitlines()),step
