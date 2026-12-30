/* Actual metadata append reservations: atomic durable receipts, bounded ACK
 * retirement, payload binding and recovery without a graceful KV close. */
#include "efs/meta_apply.h"
#include "efs/session.h"
#include "efs/kv_lsm.h"
#include "efs/txn.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include "test_tmpdir.h"
static int coord(void *ctx,const struct efs_txid *t,uint32_t shard,int *decision)
{ return efs_txn_decision_get(ctx,shard,t,decision); }
static struct efs_opid_req identity(uint64_t seq,uint64_t ack)
{
    struct efs_opid_req q={0};q.id.client_uuid[0]=17;
    q.id.session_epoch=1;q.id.seq=seq;q.ack=ack;return q;
}
static void exercise(struct efs_kv *kv,efs_ino_t ino)
{
    uint64_t off=999,wm,frontier;uint32_t open;
    struct efs_opid_req q=identity(1,0);
    assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&q,coord,kv,&off)==EFS_OK && off==0);
    assert(efs_meta_apply_append_resolve(kv,ino,off,EFS_META_APPEND_COMPLETED)==EFS_OK);
    off=999;assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&q,coord,kv,&off)==EFS_OK && off==0);
    assert(efs_meta_apply_append_reserve_durable(kv,ino,9,&q,coord,kv,&off)==EFS_ERR_INVAL);
    for(unsigned i=2;i<=EFS_OPID_REPLY_CACHE;i++) {
        q=identity(i,0);
        assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&q,coord,kv,&off)==EFS_OK && off==(i-1)*8);
        assert(efs_meta_apply_append_resolve(kv,ino,off,EFS_META_APPEND_COMPLETED)==EFS_OK);
    }
    assert(efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)==EFS_OK && !wm && !open);
    q=identity(EFS_OPID_REPLY_CACHE+1,0);off=999;
    assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&q,coord,kv,&off)==EFS_ERR_BUSY && off==999);
    assert(efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)==EFS_OK && !wm && !open);
    q=identity(EFS_OPID_REPLY_CACHE+1,EFS_OPID_REPLY_CACHE);
    assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&q,coord,kv,&off)==EFS_OK && off==8*EFS_OPID_REPLY_CACHE);
    q=identity(1,0);off=999;
    assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_STALE && off==999);
    q=identity(EFS_OPID_REPLY_CACHE+2,EFS_OPID_REPLY_CACHE+2);
    assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&q,coord,kv,&off)==EFS_ERR_INVAL);
}
static efs_ino_t create(struct efs_kv *kv)
{
    struct efs_meta_attrs at={0,0,1};efs_ino_t ino;
    assert(efs_meta_apply_init(kv,1)==EFS_OK);
    assert(efs_meta_apply_create_file(kv,&at,EFS_ROOT_INO,S_IFREG|0644,"append",&ino)==EFS_OK);
    /* K5: the appender's session is established on the inode shard. */
    struct efs_opid_req q=identity(1,0);
    assert(efs_session_establish(kv,efs_kv_inode_shard(ino),q.id.client_uuid,1)==EFS_OK);
    return ino;
}
static void cold_bounded_sweep(void)
{
    char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-sweep-batch-XXXXXX"); assert(efs_test_mkdtemp(dir));
    struct efs_kv *kv=efs_kv_lsm_open(dir,NULL); assert(kv);
    efs_ino_t ino=create(kv); struct efs_meta_row row;
    assert(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK);
    for (unsigned i=0;i<13;i++) {
        struct efs_meta_pub p={0}; p.ino=ino; p.chunk_index=i*EFS_META_LANES;
        p.new_size=(uint64_t)(p.chunk_index+1)*EFS_MIN_CHUNK_SIZE;
        p.candidate_gen=100+i; p.content_epoch=row.content_epoch;
        p.coding_profile_id=EFS_META_PROFILE_K2F1; p.now=2;
        for(unsigned f=0;f<EFS_NUM_FRAGMENTS;f++) p.ch.nodes[f]=f+1;
        assert(efs_meta_apply_publish(kv,&p)==EFS_OK);
    }
    assert(efs_meta_apply_unlink(kv,EFS_ROOT_INO,"append",3)==EFS_OK);
    efs_kv_lsm_close(kv);
    uint32_t indices[EFS_META_SWEEP_BATCH_MAX];
    for(unsigned i=0;i<EFS_META_SWEEP_BATCH_MAX;i++) indices[i]=i*EFS_META_LANES;
    pid_t child=fork(); assert(child>=0);
    if(!child) {
        kv=efs_kv_lsm_open(dir,NULL); assert(kv);
        assert(efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,0,indices,8)==EFS_ERR_BUSY);
        _exit(0); /* durable WAL, no graceful KV close */
    }
    int status; assert(waitpid(child,&status,0)==child && WIFEXITED(status) && !WEXITSTATUS(status));
    kv=efs_kv_lsm_open(dir,NULL); assert(kv);
    /* The inode is unlinked: inspect the explicit FileID key, since ordinary
     * get_chunk correctly refuses to resolve a deleted inode. */
    uint8_t key[EFS_KV_KEY_MAX], value[2048]; uint32_t kl, vl=sizeof(value);
    assert(efs_kv_key_chunk(efs_kv_lane_shard(ino,0),ino,row.generation,0,
                            8*EFS_META_LANES,key,&kl)==EFS_OK);
    assert(efs_kv_get(kv,key,kl,value,&vl)==EFS_OK);
    assert(efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,0,indices,8)==EFS_ERR_BUSY);
    vl=sizeof(value); assert(efs_kv_get(kv,key,kl,value,&vl)==EFS_OK);
    uint32_t n;
    assert(efs_meta_lane_sweep_select(kv,ino,row.generation,0,indices,&n)==EFS_OK && n==5);
    assert(efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,0,indices,n)==EFS_OK);
    assert(efs_meta_apply_lane_sweep_batch(kv,ino,row.generation,0,indices,n)==EFS_OK);
    efs_kv_lsm_close(kv);
    DIR *d=opendir(dir); assert(d); struct dirent *e;
    while((e=readdir(d))) {if(e->d_name[0]=='.')continue;char path[512];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);assert(!unlink(path));}
    closedir(d); assert(!rmdir(dir));
    puts("bounded sweep: exact-key retry after ungraceful KV recovery PASS");
}

int main(void)
{
    cold_bounded_sweep();
    struct efs_kv *kv=efs_kv_mem_create();assert(kv);efs_ino_t ino=create(kv);
    struct efs_opid_req q=identity(1,0);uint64_t off=999;
    assert(efs_kv_mem_fail_next_batch(kv)==EFS_OK);
    assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&q,coord,kv,&off)==EFS_ERR_IO);
    assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_NOT_FOUND);
    uint64_t wm,frontier;uint32_t open;
    assert(efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)==EFS_OK && !wm && !open);
    exercise(kv,ino);
    assert(efs_meta_apply_check(kv)==EFS_OK);
    struct efs_meta_row row;assert(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK);
    assert(efs_meta_apply_unlink(kv,EFS_ROOT_INO,"append",2)==EFS_OK);
    assert(efs_meta_apply_reap_done(kv,ino,row.generation)==EFS_OK);
    q=identity(EFS_OPID_REPLY_CACHE+1,EFS_OPID_REPLY_CACHE);assert(efs_meta_append_result(kv,ino,8,&q,&off)==EFS_ERR_NOT_FOUND);
    assert(efs_meta_apply_get_inode(kv,ino,&row)==EFS_ERR_NOT_FOUND);
    efs_kv_mem_free(kv);
    char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-append-receipt-XXXXXX");assert(efs_test_mkdtemp(dir));
    kv=efs_kv_lsm_open(dir,NULL);assert(kv);ino=create(kv);efs_kv_lsm_close(kv);
    pid_t child=fork();assert(child>=0);
    if(!child){kv=efs_kv_lsm_open(dir,NULL);assert(kv);exercise(kv,ino);_exit(0);}
    int status;assert(waitpid(child,&status,0)==child && WIFEXITED(status) && !WEXITSTATUS(status));
    kv=efs_kv_lsm_open(dir,NULL);assert(kv);q=identity(EFS_OPID_REPLY_CACHE+1,EFS_OPID_REPLY_CACHE);
    assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&q,coord,kv,&off)==EFS_OK && off==8*EFS_OPID_REPLY_CACHE);
    q=identity(1,0);assert(efs_meta_apply_append_reserve_durable(kv,ino,8,&q,coord,kv,&off)==EFS_ERR_STALE);
    assert(efs_meta_apply_append_state(kv,ino,&wm,&frontier,&open)==EFS_OK && wm==8*(EFS_OPID_REPLY_CACHE+1) && open==1);
    efs_kv_lsm_close(kv);
    DIR *d=opendir(dir);assert(d);struct dirent *e;
    while((e=readdir(d))) {if(e->d_name[0]=='.')continue;char p[512];snprintf(p,sizeof(p),"%s/%s",dir,e->d_name);assert(!unlink(p));}
    closedir(d);assert(!rmdir(dir));puts("append durable receipt: atomic reservation, bounded ACK retirement, payload binding and crash recovery PASS");
    return 0;
}
