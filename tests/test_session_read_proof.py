#!/usr/bin/env python3
"""Actual session reader: same-request group reuse, errors and fresh defaults."""
from pathlib import Path
import os,re,subprocess,sys,tempfile,shlex
import sanitize_env
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host','EFS_SESSION_READ_SOURCE')
a=s.index('static int host_session_get_covered(');b=s.index('/* ESTABLISH must follow',a)
view_start=s.index('/* Files whose other group a query on this member is telling.')
park=re.search(r'#define HOST_DELEGATION_PARK_MS \d+\n',s).group(0)
stop=s[s.index('void server_raft_host_stop(void)'):]
stop=stop[:stop.index('\n}')]
assert 'host_delegation_tell_stop();' in stop, 'a stopping member does not wake the queries waiting for a teller'
view=s[view_start:s.index('\n}',s.index('static int host_delegation_view(',view_start))+2]
c=r'''
#include "efs/session.h"
#include "efs/protocol.h"
#include "efs/raft.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
#include <pthread.h>
#include <stdatomic.h>
#include <time.h>
#include <unistd.h>
'''+park+r'''#define HOST_SESS_REG_LEN 26
#define HOST_SESS_HDR_LEN 18
struct efs_raft_host {struct efs_kv *kv;};
static int reads,session_gets,read_error,get_error;
static struct efs_session_rec current;
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)
{(void)h;assert(group==0||group==2);reads++;*hint=7;return read_error;}
int efs_session_get(struct efs_kv *kv,const uint8_t uuid[EFS_OPID_UUID_LEN],struct efs_session_rec *out)
{(void)kv;assert(uuid[0]==11);session_gets++;if(get_error)return get_error;*out=current;return EFS_OK;}
int efs_session_bit_get(const uint8_t *bits,uint32_t shard){return !!(bits[shard/8]&(1u<<(shard%8)));}
#include "efs/delegation.h"
static int sync_rc, view_error[2];
static struct efs_delegation initial, after;
/* Counters and switches are atomic: the waiting cases call the query from two threads. */
static _Atomic int view_gets, syncs, synced, accepting = 1, hold_first, release;
static int host_accepting(struct efs_raft_host *h) { (void)h; return accepting; }
int efs_delegation_get(struct efs_kv *kv, efs_ino_t file, uint64_t gen, struct efs_delegation *state)
{
    (void)kv;
    assert((file == 4200 || file == 4201) && gen == 19);
    view_gets++;
    int index = synced ? 1 : 0; /* the row as it was, then the row after a query told the other group */
    if (view_error[index])
        return view_error[index];
    *state = index ? after : initial;
    return EFS_OK;
}
static int host_delegation_sync(struct efs_raft_host *h, uint8_t group, efs_ino_t file,
                                uint64_t gen, const struct efs_delegation *state)
{
    (void)h;
    assert(group == 2 && (file == 4200 || file == 4201) && gen == 19 && state->mirror_pending);
    assert(state->revision == initial.revision && !reads);
    if (syncs++ == 0 && hold_first)
        while (!release)
            usleep(1000);
    synced = 1;
    return sync_rc;
}
'''+view+r'''
static void check_view(struct efs_raft_host *h, int expected, int fresh_proofs, int gets)
{
    struct efs_delegation state;
    int hint = -1;
    reads = view_gets = syncs = synced = 0;
    int actual = host_delegation_view(h, 2, 4200, 19, &hint, &state);
    if (actual != expected)
        fprintf(stderr, "query rc=%d expected=%d sync=%d revision=%llu next=%llu\n",
                actual, expected, sync_rc, (unsigned long long)initial.revision,
                (unsigned long long)after.revision);
    assert(actual == expected);
    assert(reads == fresh_proofs && view_gets == gets);
    assert(hint == (fresh_proofs ? 7 : -1));
    if (expected == EFS_OK)
        assert(state.revision == (gets == 1 ? initial.revision : after.revision) && !state.mirror_pending);
    for (int i = 0; i < 64; i++)
        assert(!telling[i]); /* every way out gives the file's cell back */
}
static void check_mirror_reobservation(struct efs_raft_host *h)
{
    view_error[0] = EFS_ERR_IO;
    check_view(h, EFS_ERR_IO, 0, 1);
    view_error[0] = EFS_OK;
    initial.revision = after.revision = 10;
    check_view(h, EFS_OK, 0, 1);
    initial.mirror_pending = 1;
    check_view(h, EFS_OK, 0, 3);
    sync_rc = EFS_ERR_STALE;
    after.revision = 11;
    check_view(h, EFS_OK, 1, 3);
    view_error[1] = EFS_ERR_IO;
    check_view(h, EFS_ERR_IO, 1, 3);
    view_error[1] = EFS_OK;
    after.mirror_pending = 1;
    check_view(h, EFS_ERR_BUSY, 1, 3);
    after.mirror_pending = 0;
    after.revision = 10;
    check_view(h, EFS_ERR_STALE, 1, 3);
    after.revision = 9;
    check_view(h, EFS_ERR_STALE, 1, 3);
    read_error = EFS_ERR_NOT_PRIMARY;
    check_view(h, EFS_ERR_NOT_PRIMARY, 1, 2);
    read_error = EFS_OK;
    sync_rc = EFS_ERR_DELEGATION;
    check_view(h, EFS_ERR_DELEGATION, 0, 2);
}

/* The timed wait: one query per file tells the other group on this member, a second one waits for it. */
struct asked { struct efs_raft_host *h; efs_ino_t file; int rc; double took; };
static double seconds(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
static void *ask(void *arg)
{
    struct asked *a = arg;
    struct efs_delegation state;
    int hint = -1;
    double start = seconds();
    a->rc = host_delegation_view(a->h, 2, a->file, 19, &hint, &state);
    a->took = seconds() - start;
    return NULL;
}
static void teller_starts(struct efs_raft_host *h, pthread_t *thread, struct asked *first)
{
    reads = view_gets = syncs = synced = release = 0;
    hold_first = accepting = 1;
    *first = (struct asked){ h, 4200, -1, 0 };
    assert(!pthread_create(thread, NULL, ask, first));
    while (!syncs)
        usleep(1000); /* the first query is now telling and holds the file's cell */
}
static void check_waits(struct efs_raft_host *h)
{
    pthread_t teller, waiter;
    struct asked first, second = { h, 4200, -1, 0 }, other = { h, 4201, -1, 0 };
    double park = HOST_DELEGATION_PARK_MS / 1000.0;
    view_error[0] = view_error[1] = sync_rc = read_error = EFS_OK;
    initial.revision = after.revision = 10;
    initial.mirror_pending = 1;
    after.mirror_pending = 0;

    /* 1. The teller finishes: the waiter reads the row again, finds it told and tells nothing itself. A query for
     * another file meanwhile does not wait. */
    teller_starts(h, &teller, &first);
    ask(&other);
    assert(other.rc == EFS_OK && other.took < 0.6 && syncs == 2);
    synced = 0; /* the other file's telling is not this file's */
    int gets = view_gets;
    assert(!pthread_create(&waiter, NULL, ask, &second));
    while (view_gets == gets)
        usleep(1000); /* the waiter has read the row and goes to wait */
    usleep(100000);
    release = 1;
    pthread_join(teller, NULL);
    pthread_join(waiter, NULL);
    assert(first.rc == EFS_OK && second.rc == EFS_OK && syncs == 2);

    /* 2. The teller does not come back (its step waits for a leader that does not answer): the waiter waits the one
     * bound, then tells as well and answers. It never waits longer than the bound for the teller. */
    teller_starts(h, &teller, &first);
    assert(!pthread_create(&waiter, NULL, ask, &second));
    pthread_join(waiter, NULL);
    assert(second.rc == EFS_OK && syncs == 2);
    assert(second.took >= park - 0.01 && second.took < park + 2);
    release = 1;
    pthread_join(teller, NULL);

    /* 2b. The member stops while the waiter is parked: the stop wakes it, it tells and answers at once. */
    teller_starts(h, &teller, &first);
    gets = view_gets;
    assert(!pthread_create(&waiter, NULL, ask, &second));
    while (view_gets == gets)
        usleep(1000);
    usleep(100000);
    accepting = 0;
    host_delegation_tell_stop();
    pthread_join(waiter, NULL);
    assert(second.rc == EFS_OK && syncs == 2);
    assert(second.took < 0.6);

    /* 3. A query that arrives on a stopping member while another tells does not wait at all. */
    synced = 0;
    ask(&second);
    assert(second.rc == EFS_OK && syncs == 3 && second.took < 0.6);
    release = 1;
    pthread_join(teller, NULL);
    assert(first.rc == EFS_OK);
    for (int i = 0; i < 64; i++)
        assert(!telling[i]);

    /* 4. Table full (64 other files being told): the query tells without a cell and clears nobody else's. */
    for (int i = 0; i < 64; i++)
        telling[i] = 9000 + i;
    hold_first = 0;
    accepting = 1;
    syncs = synced = 0;
    ask(&second);
    assert(second.rc == EFS_OK && syncs == 1 && second.took < 0.6);
    for (int i = 0; i < 64; i++) {
        assert(telling[i] == (efs_ino_t)(9000 + i));
        telling[i] = 0;
    }
    initial.mirror_pending = 0;
}
'''+s[a:b]+r'''
int main(void) {
 struct efs_raft_host h={0};uint8_t query[22]={0};query[2]=11;query[21]=1;
 current.epoch=5;current.state=EFS_SESSION_ACTIVE;current.touched[0]=2;
 uint64_t salt=0;int hint=-1;
 assert(!host_session_get(&h,query,sizeof(query),2,&hint,&salt));
 assert(reads==1&&session_gets==1&&salt==((uint64_t)5|((uint64_t)EFS_SESSION_ACTIVE<<32)|(1ull<<40)));
 reads=session_gets=0;assert(!host_session_get_covered(&h,query,sizeof(query),2,&hint,&salt,1u<<2));assert(!reads&&session_gets==1);
 reads=session_gets=0;assert(!host_session_get_covered(&h,query,sizeof(query),2,&hint,&salt,1u<<0));assert(reads==1&&session_gets==1);
 reads=session_gets=0;
 /* The proof is request-local: every ordinary next request reads again. */
 assert(!host_session_get(&h,query,sizeof(query),2,&hint,&salt));assert(reads==1&&session_gets==1);
 reads=session_gets=0;read_error=EFS_ERR_BUSY;salt=99;
 assert(host_session_get_covered(&h,query,sizeof(query),2,&hint,&salt,0)==EFS_ERR_BUSY);
 assert(reads==1&&!session_gets&&salt==99);
 read_error=0;get_error=EFS_ERR_IO;reads=session_gets=0;
 assert(host_session_get_covered(&h,query,sizeof(query),2,&hint,&salt,1u<<2)==EFS_ERR_IO);assert(!reads&&session_gets==1&&salt==99);
 get_error=0;current.epoch=6;current.state=EFS_SESSION_FENCING;
 assert(!host_session_get_covered(&h,query,sizeof(query),2,&hint,&salt,1u<<2));
 assert((uint32_t)salt==6&&(uint8_t)(salt>>32)==EFS_SESSION_FENCING);
 /* Bitmap queries retain their original decoding and bounds. */
 query[18]=0;query[19]=0;query[20]=16;query[21]=0;
 current.touched[0]=0xa5;assert(!host_session_get(&h,query,sizeof(query),0,&hint,&salt));assert(salt==0xa5);
 query[18]=0xff;assert(host_session_get(&h,query,sizeof(query),0,&hint,&salt)==EFS_ERR_INVAL);
 check_mirror_reobservation(&h);
 check_waits(&h);
 puts("session reader: matching request proof only, ordinary/foreign fresh reads, live epoch/state/bitmap and hard refusal; one teller per file, a waiter waits at most the bound PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-session-read-proof-') as td:
 p=Path(td)/'test.c';p.write_text(c);binary=p.with_suffix('')
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread']+sanitize_env.cflags()+['-I'+str(root/'include'),str(p),'-o',str(binary)],check=True)
 subprocess.run([str(binary)],check=True,timeout=30)
