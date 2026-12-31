#!/usr/bin/env python3
"""Saturate real namespace mutation admission; no unidentified RPC may escape."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
root=Path(__file__).resolve().parents[1]
code=(root/'src/client/inode_rpc.c').read_text()
def function(name):
    match=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',code,re.M)
    assert match,name
    return code[match.start():code.index('\n}',match.end())+2]
ops=Path(os.environ.get('OPID_CREATE_OPS_SOURCE',root/'src/client/ops.c')).read_text()
a=ops.index('int efs_client_create_result_inode(');b=ops.index('\n}',a)+2
create_api=ops[a:b]
a=ops.index('int efs_client_symlink_result(');b=ops.index('\n}',a)+2
create_api+=ops[a:b]
namespace_api=[]
for name in ('first_child_name_cb','efs_client_unlink','efs_client_link'):
    m=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',ops,re.M)
    assert m,name
    namespace_api.append(ops[m.start():ops.index('\n}',m.end())+2])

source=r'''
#include "client_internal.h"
#include "efs/protocol.h"
static void vic_mut(uint64_t i) __attribute__((unused));static void vic_mut(uint64_t i){(void)i;}
static void vic_note(const struct efs_inode *n) __attribute__((unused));static void vic_note(const struct efs_inode *n){(void)n;}
#include "efs/opid.h"
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <time.h>
#include <stdatomic.h>
struct efs_client g_client;
static void rpc_learn_create_leader(efs_ino_t p,const struct efs_msg_inode_reply*r){(void)p;(void)r;}
static void collect_idle_edge(void){}
static pthread_mutex_t opid_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t opid_cv=PTHREAD_COND_INITIALIZER;
static pthread_cond_t opid_turn_cv=PTHREAD_COND_INITIALIZER;
static unsigned changes, turns, turn_sleeps;
static int record_wake(pthread_cond_t *cv) {
    if(cv==&opid_cv) changes++;
    if(cv==&opid_turn_cv) turns++;
    return pthread_cond_broadcast(cv);
}
static int record_wait(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *until) {
    if(cv==&opid_turn_cv) turn_sleeps++;
    return pthread_cond_timedwait(cv,mu,until);
}
#define pthread_cond_broadcast record_wake
#define pthread_cond_timedwait record_wait
static uint64_t test_deadline;
static atomic_int cancelled;
static uint64_t mono_ms(void) {struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
int efs_client_rpc_past_deadline(void) {return atomic_load(&cancelled) || (test_deadline && mono_ms()>=test_deadline);}
int efs_client_victim_known(efs_ino_t i,int r,struct efs_victim *v){(void)i;(void)r;(void)v;return 0;}
int efs_client_victim_lookup(efs_ino_t p,const char *n,struct efs_victim *v){(void)p;(void)n;memset(v,0,sizeof(*v));return 0;}
uint64_t efs_client_rpc_deadline_ms(void) {return test_deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d) {test_deadline=d;}
static int admit_rc;
int efs_client_report_admit(uint64_t n) {(void)n;return admit_rc;}
void efs_client_report_unreserve(void) {}
static unsigned clean_stages;
static void create_stage_inode(efs_ino_t p,const char *n,uint32_t m,uid_t u,gid_t g,const struct efs_inode *o,int publish) {(void)p;(void)n;(void)m;(void)u;(void)g;(void)o;if(!publish)clean_stages++;}
static unsigned pins,dir_locks;
void efs_client_stage_pin(efs_ino_t ino) {(void)ino;pins++;}
void efs_client_stage_unpin(efs_ino_t ino) {(void)ino;assert(pins);pins--;}
void efs_client_stage_evict_ino(efs_ino_t ino) {(void)ino;}
void efs_client_stage_touch(efs_ino_t ino) {(void)ino;}
void efs_client_map_opened(efs_ino_t ino){(void)ino;}
void efs_client_lock_dir(efs_ino_t ino) {(void)ino;dir_locks++;}
void efs_client_unlock_dir(efs_ino_t ino) {(void)ino;assert(dir_locks);dir_locks--;}
void efs_client_lock_dirs2(efs_ino_t a,efs_ino_t b) {(void)a;(void)b;dir_locks++;}
void efs_client_unlock_dirs2(efs_ino_t a,efs_ino_t b) {(void)a;(void)b;assert(dir_locks);dir_locks--;}
int efs_export_lookup(struct efs_export *ex,efs_ino_t p,const char *n,struct efs_inode *o) {(void)ex;(void)p;(void)n;(void)o;return EFS_ERR_NOT_FOUND;}
int efs_export_dir_empty(struct efs_export *ex,efs_ino_t i) {(void)ex;(void)i;return 1;}
int efs_export_foreach_child(struct efs_export *ex,efs_ino_t p,efs_child_cb cb,void *arg) {(void)ex;(void)p;(void)cb;(void)arg;return 0;}
const char *efs_export_inode_name(const struct efs_export *ex,uint64_t slot) {(void)ex;(void)slot;return "unused";}
int efs_export_unlink_name_ex(struct efs_export *ex,efs_ino_t p,const char *n,int keep) {(void)ex;(void)p;(void)n;(void)keep;return EFS_OK;}
int efs_export_nlink_dec_ex(struct efs_export *ex,efs_ino_t i,struct efs_inode *o,int keep) {(void)ex;(void)i;(void)o;(void)keep;return EFS_OK;}
int efs_export_link(struct efs_export *ex,efs_ino_t i,efs_ino_t p,const char *n) {(void)ex;(void)i;(void)p;(void)n;return EFS_OK;}
int efs_export_upsert_inode(struct efs_export *ex,const struct efs_inode *i) {(void)ex;(void)i;return EFS_OK;}
int efs_export_upsert_namespace(struct efs_export *ex,const struct efs_inode *i) {(void)ex;(void)i;return EFS_OK;}
static unsigned calls, bootstrap_busy, bootstrap_checks;
static uint64_t bootstrap_next;
int efs_client_session_check(void) {
    bootstrap_checks++;
    if (bootstrap_busy) {assert(g_client.opid_next==bootstrap_next);bootstrap_busy--;return EFS_ERR_BUSY;}
    return EFS_OK;
}
static int rpc_writer_retry_pause(unsigned attempt) {(void)attempt;usleep(10000);return efs_client_rpc_past_deadline()?EFS_ERR_BUSY:EFS_OK;}

static uint64_t last_ack,last_seq;
static efs_ino_t owner_parent;
static int rpc_status_to_efs(uint8_t status) { return status?EFS_ERR_IO:EFS_OK; }
static int send_msg(uint8_t type,const void *buf,uint32_t length,void *out,uint32_t outlen) {
    assert(!dir_locks);assert(!pthread_mutex_trylock(&g_client.idx_mu));pthread_mutex_unlock(&g_client.idx_mu);
    (void)type;assert(length>EFS_OPID_WIRE_LEN);calls++;
    struct efs_opid_req q;
    efs_opid_req_unpack(&q,(const uint8_t *)buf+length-EFS_OPID_WIRE_LEN);
    assert(efs_opid_req_valid(&q));last_ack=q.ack;last_seq=q.id.seq;
    assert(outlen==sizeof(struct efs_msg_inode_reply));memset(out,0,outlen);
    struct efs_msg_inode_reply *reply=out;reply->inode.parent=1;reply->inode.ino=42;
    if(type==EFS_MSG_INODE_CREATE){
        struct efs_msg_inode_create req;memcpy(&req,buf,sizeof(req));reply->inode.parent=req.parent;
    }
    strcpy(reply->inode.name,"test");return EFS_OK;
}
static int rpc_send_recv_owner(efs_ino_t ino,uint8_t type,const void *buf,uint32_t length,
                              uint8_t reply,void *out,uint32_t outlen) {
    owner_parent=ino;(void)reply;return send_msg(type,buf,length,out,outlen);
}
static int rpc_send_recv_dual(uint8_t type,const void *buf,uint32_t length,uint8_t reply,
                              void *out,uint32_t outlen,int unused) {
    owner_parent=0;(void)reply;(void)unused;return send_msg(type,buf,length,out,outlen);
}
'''+'\n'.join(function(name) for name in ('opid_seed_locked','opid_take_locked','opid_begin','opid_end','opid_suffix',
                                        'rpc_create_target','efs_client_rpc_create','efs_client_rpc_symlink','efs_client_rpc_unlink',
                                        'efs_client_rpc_rename_at','efs_client_rpc_link'))+create_api+'\n'.join(namespace_api)+r'''
static pthread_mutex_t hold_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t hold_cv=PTHREAD_COND_INITIALIZER;
static unsigned ready;
static int release_workers,slots[EFS_OPID_REPLY_CACHE];
static struct efs_opid_req concurrent[EFS_OPID_REPLY_CACHE];
static void *hold_identity(void *value) {
    unsigned i=(unsigned)(uintptr_t)value;
    slots[i]=opid_begin(&concurrent[i]);assert(slots[i]>=0);
    pthread_mutex_lock(&hold_mu);ready++;pthread_cond_broadcast(&hold_cv);
    while(!release_workers)pthread_cond_wait(&hold_cv,&hold_mu);
    pthread_mutex_unlock(&hold_mu);opid_end(slots[i]);return NULL;
}
static void *release_oldest(void *value) {
    struct timespec delay={1,250000000};nanosleep(&delay,NULL);
    opid_end((int)(intptr_t)value);return NULL;
}
static void *cancel_waiter(void *unused) {
    (void)unused;usleep(80000);atomic_store(&cancelled,1);return NULL;
}
static void *release_two(void *unused) {
    (void)unused;usleep(100000);opid_end(5); /* an identity ends, still no room */
    struct timespec delay={1,150000000};nanosleep(&delay,NULL);opid_end(0);return NULL;
}
int main(void) {
    assert(sizeof(g_client.opid_inflight) / sizeof(g_client.opid_inflight[0]) == EFS_OPID_REPLY_CACHE);
    assert(!pthread_mutex_init(&g_client.idx_mu,NULL));
    struct efs_opid_req held[EFS_OPID_REPLY_CACHE],q;
    bootstrap_next=g_client.opid_next;bootstrap_busy=3;test_deadline=mono_ms()+200;
    assert(efs_client_rpc_create(1,1,"test",S_IFDIR|0700,0,0,0,NULL,NULL)==EFS_OK);
    assert(calls==1 && bootstrap_checks==4);calls=0;test_deadline=0;
    bootstrap_next=g_client.opid_next;bootstrap_busy=100;test_deadline=mono_ms()+20;
    assert(efs_client_rpc_create(1,1,"test",S_IFDIR|0700,0,0,0,NULL,NULL)==EFS_ERR_BUSY);
    assert(!calls && g_client.opid_next==bootstrap_next);bootstrap_busy=0;test_deadline=0;
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])==i);
    uint64_t next=g_client.opid_next;
    assert(efs_client_rpc_create(1,1,"test",S_IFREG|0600,0,0,0,NULL,NULL)==EFS_ERR_BUSY);
    assert(efs_client_rpc_unlink(1,1,"test",0,NULL)==EFS_ERR_BUSY);
    assert(efs_client_rpc_rename_at(1,1,"test",1,"new",NULL,NULL)==EFS_ERR_BUSY);
    assert(efs_client_rpc_link(1,2,1,"test",NULL)==EFS_ERR_BUSY);
    assert(!calls && g_client.opid_next==next);
    uint64_t begin=mono_ms();test_deadline=begin+20;
    assert(opid_begin(&q)<0 && !q.id.seq && g_client.opid_next==next);
    assert(mono_ms()-begin<200);test_deadline=0;
    assert(turn_sleeps>0);
    changes=turns=0;
    opid_end(7);
    assert(changes==1 && turns==0);
    /* A free object slot is insufficient: higher known sequences are still
     * unacknowledgeable while the oldest remains unresolved. */
    assert(efs_client_rpc_unlink(1,1,"test",0,NULL)==EFS_ERR_BUSY && !calls);
    opid_end(0);
    assert(changes==2 && turns==1);
    assert(efs_client_rpc_unlink(1,1,"test",0,NULL)==EFS_OK);
    assert(calls==1 && last_seq==next && last_ack==held[1].id.seq-1);
    assert(g_client.opid_inflight[1]==held[1].id.seq);
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
    pthread_t workers[EFS_OPID_REPLY_CACHE];pthread_attr_t attr;
    assert(!pthread_attr_init(&attr));assert(!pthread_attr_setstacksize(&attr,256*1024));
    for(unsigned i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(!pthread_create(&workers[i],&attr,hold_identity,(void *)(uintptr_t)i));
    pthread_mutex_lock(&hold_mu);
    while(ready<EFS_OPID_REPLY_CACHE)pthread_cond_wait(&hold_cv,&hold_mu);
    pthread_mutex_unlock(&hold_mu);
    for(unsigned i=0;i<EFS_OPID_REPLY_CACHE;i++)for(unsigned j=0;j<i;j++){
        assert(slots[i]!=slots[j]);assert(concurrent[i].id.seq!=concurrent[j].id.seq);
    }
    unsigned before=calls;
    assert(efs_client_rpc_create(1,1,"test",S_IFREG|0600,0,0,0,NULL,NULL)==EFS_ERR_BUSY);
    assert(efs_client_rpc_unlink(1,1,"test",0,NULL)==EFS_ERR_BUSY);
    assert(efs_client_rpc_rename_at(1,1,"test",1,"new",NULL,NULL)==EFS_ERR_BUSY);
    assert(efs_client_rpc_link(1,2,1,"test",NULL)==EFS_ERR_BUSY);
    assert(calls==before);
    pthread_mutex_lock(&hold_mu);release_workers=1;pthread_cond_broadcast(&hold_cv);pthread_mutex_unlock(&hold_mu);
    for(unsigned i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(!pthread_join(workers[i],NULL));
    pthread_attr_destroy(&attr);
    assert(efs_client_rpc_unlink(1,1,"test",0,NULL)==EFS_OK && calls==before+1);
    printf("%u simultaneous production identity owners: unique slots/sequences, saturation refuses four mutations, released admission recovers PASS\n", (unsigned)EFS_OPID_REPLY_CACHE);
    /* A later completed burst cannot reuse the oldest live receipt slot.
     * CREATE waits before allocation, then emits exactly one new identity. */
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])>=0);
    for(int i=1;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
    uint64_t admission_next=g_client.opid_next;before=calls;
    pthread_t releaser;assert(!pthread_create(&releaser,NULL,release_oldest,(void *)(intptr_t)0));
    begin=mono_ms();test_deadline=begin+3000;
    assert(efs_client_rpc_create(1,1,"test",S_IFLNK|0777,0,0,0,NULL,NULL)==EFS_OK);
    assert(!pthread_join(releaser,NULL));
    assert(mono_ms()-begin>=1200 && mono_ms()-begin<3000);
    assert(calls==before+1 && last_seq==admission_next && g_client.opid_next==admission_next+1);
    assert(last_ack==admission_next-1);test_deadline=0;
    /* Public direct-library CREATE shares the normal I/O envelope with
     * admission, rather than failing at the inner one-second fallback. */
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])>=0);
    for(int i=1;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
    assert(!test_deadline);
    assert(!pthread_create(&releaser,NULL,release_oldest,(void *)(intptr_t)0));
    efs_ino_t created=0;before=calls;begin=mono_ms();
    assert(efs_client_create_result_inode(1,"test",S_IFDIR|0700,0,0,0,&created,NULL)==EFS_OK);
    assert(!pthread_join(releaser,NULL));
    assert(created==42 && calls==before+1 && mono_ms()-begin>=1200 && mono_ms()-begin<3000);
    assert(!test_deadline); /* owned scope restored */
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])>=0);
    before=calls;test_deadline=mono_ms()+20;uint64_t inherited=test_deadline;
    assert(efs_client_create_result_inode(1,"test",S_IFDIR|0700,0,0,0,&created,NULL)==EFS_ERR_BUSY);
    assert(calls==before && test_deadline==inherited);test_deadline=0;
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
    admit_rc=EFS_ERR_BUSY;
    assert(efs_client_create_result_inode(1,"test",S_IFREG|0600,0,0,0,&created,NULL)==EFS_ERR_BUSY);
    assert(!test_deadline && calls==before);admit_rc=0;
    /* Direct admission (also used by UNLINK/LINK/lease/append) has no
     * CREATE wrapper retry to hide premature one-second refusal. */
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])>=0);
    for(int i=1;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
    admission_next=g_client.opid_next;
    assert(!pthread_create(&releaser,NULL,release_oldest,(void *)(intptr_t)0));
    begin=mono_ms();test_deadline=begin+3000;
    int admitted=opid_begin(&q);
    assert(admitted>=0 && q.id.seq==admission_next && q.ack==admission_next-1);
    assert(!pthread_join(releaser,NULL));
    assert(mono_ms()-begin>=1200 && mono_ms()-begin<3000);
    opid_end(admitted);test_deadline=0;
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])>=0);
    admission_next=g_client.opid_next;before=calls;begin=mono_ms();test_deadline=begin+20;
    assert(efs_client_rpc_create(1,1,"test",S_IFDIR|0700,0,0,0,NULL,NULL)==EFS_ERR_BUSY);
    assert(mono_ms()-begin<200 && calls==before && g_client.opid_next==admission_next);
    test_deadline=mono_ms()+3000;admission_next=g_client.opid_next;
    assert(!pthread_create(&releaser,NULL,cancel_waiter,NULL));
    begin=mono_ms();assert(opid_begin(&q)<0 && !q.id.seq);
    assert(!pthread_join(releaser,NULL));
    assert(mono_ms()-begin<300 && g_client.opid_next==admission_next);
    assert(g_client.opid_inflight[0]);atomic_store(&cancelled,0);
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
    test_deadline=0;
    puts("namespace admission: waits before allocation, exact one identity, inherited deadline sends nothing PASS");
    /* Real public UNLINK/RMDIR/LINK wrappers must wait past the unrelated
     * fallback while one healthy older operation owns the receipt frontier.
     * The transport is mocked only after actual opid admission succeeds. */
    for (unsigned op=0;op<3;op++) {
        for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])>=0);
        for(int i=1;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
        admission_next=g_client.opid_next;before=calls;begin=mono_ms();
        assert(!pthread_create(&releaser,NULL,release_oldest,(void *)(intptr_t)0));
        int rc=op==2?efs_client_link(2,1,"test"):efs_client_unlink(1,"test",op==1);
        assert(rc==EFS_OK && "public namespace admission must share the normal I/O envelope");
        assert(!pthread_join(releaser,NULL));
        assert(mono_ms()-begin>=1200 && mono_ms()-begin<3000);
        assert(calls==before+1 && last_seq==admission_next && g_client.opid_next==admission_next+1);
        assert(!test_deadline && !pins && !dir_locks);
        for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])>=0);
        admission_next=g_client.opid_next;before=calls;begin=mono_ms();
        test_deadline=begin+20;uint64_t inherited=test_deadline;
        rc=op==2?efs_client_link(2,1,"test"):efs_client_unlink(1,"test",op==1);
        assert(rc==EFS_ERR_BUSY && calls==before && g_client.opid_next==admission_next);
        assert(test_deadline==inherited && mono_ms()-begin<200 && !pins && !dir_locks);
        test_deadline=0;
        for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
    }
    puts("public UNLINK/RMDIR/LINK: healthy delayed frontier, one identity, inherited deadline and pin cleanup PASS");
    before=calls;
    admit_rc=EFS_ERR_BUSY; /* Metadata symlinks need no data-publication credit. */
    unsigned clean_before=clean_stages;created=0;
    assert(efs_client_symlink_result(1,"test",(const uint8_t*)"target",6,0,0,&created)==EFS_OK);
    assert(created==42 && calls==before+1 && clean_stages==clean_before+1 && !test_deadline);
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])>=0);
    before=calls;test_deadline=mono_ms()+20;inherited=test_deadline;created=42;
    assert(efs_client_symlink_result(1,"test",(const uint8_t*)"target",6,0,0,&created)==EFS_ERR_BUSY);
    assert(!created && calls==before && clean_stages==clean_before+1 && test_deadline==inherited);
    test_deadline=0;admit_rc=0;
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
    puts("atomic symlink: clean staging without REPORT admission; failed admission restores inherited deadline PASS");
    /* K171: in a wait scope without a deadline the sleep passes one second,
     * records the identities that end meanwhile, and ends when progress stops. */
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])>=0);
    pthread_t scoped_releaser;fake_scope=1;fake_moves=0;assert(!test_deadline);
    assert(!pthread_create(&scoped_releaser,NULL,release_two,NULL));
    begin=mono_ms();int turned=opid_begin(&q);
    assert(turned>=0 && mono_ms()-begin>=1150 && fake_moves);
    assert(!pthread_join(scoped_releaser,NULL));fake_scope=0;
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)assert(opid_begin(&held[i])>=0);
    fake_scope=1;fake_stall=3;begin=mono_ms();assert(opid_begin(&q)<0 && mono_ms()-begin<500);
    fake_scope=fake_stall=0;
    for(int i=0;i<EFS_OPID_REPLY_CACHE;i++)opid_end(i);
    /* Nested directory requests prefer the parent group only when every
     * voter hosts both groups. Root, unknown and larger sets stay dual. */
    for(unsigned nodes=0;nodes<=4;nodes++){
        g_client.node_count=nodes;
        for(efs_ino_t parent=EFS_ROOT_INO;parent<=3;parent++){
            owner_parent=99;before=calls;next=g_client.opid_next;
            assert(efs_client_rpc_create(1,parent,"test",S_IFDIR|0700,0,0,0,NULL,NULL)==EFS_OK);
            assert(calls==before+1 && last_seq==next && g_client.opid_next==next+1);
            assert(owner_parent==((parent!=EFS_ROOT_INO && nodes>=1 && nodes<=3)?parent:0));
        }
    }
    puts("MKDIR owner routing and one identity per request PASS");
    before=calls;
    g_client.opid_next=UINT64_MAX;
    begin=mono_ms();test_deadline=begin+3000;
    assert(efs_client_rpc_create(1,1,"test",S_IFDIR|0700,0,0,0,NULL,NULL)==EFS_ERR_BUSY);
    assert(mono_ms()-begin<200 && calls==before);test_deadline=0;
    assert(opid_begin(&q)<0 && !efs_opid_req_valid(&q));
    assert(g_client.opid_next==UINT64_MAX);
    puts("namespace opid saturation: four mutations send nothing, released admission keeps watermark, sequence overflow refused PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-opid-admit-') as work:
    path=Path(work)/'test.c';path.write_text(source)
    binary=path.with_suffix('')
    subprocess.run([os.environ.get('CC','cc'),'-std=gnu11', '-include', str(root/'src/client/progress.h'),'-include', str(root/'tests/k171_wait_stubs.h'),'-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-pthread',
                    '-I'+str(root/'include'),'-I'+str(root/'src/client'),str(path),str(root/'src/sim/opid.c'),'-o',str(binary)],check=True)
    subprocess.run([str(binary)],check=True)
