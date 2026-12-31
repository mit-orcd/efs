#!/usr/bin/env python3
"""K136: run the production digest with the real LSM and a controlled apply between pin and scan."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import csrc

root = Path(__file__).resolve().parents[1]
src = csrc.module('raft_host')
digest = src[src.index('struct kvd_scan {'):src.index('/* W145 repair: mark one hosted group')]
cli = (root/'src/mgmt/efs_mgmt.c').read_text()
command = cli[cli.index('static int cmd_kvdigest('):cli.index('static int cmd_raft_status(')]
probe = re.search(r'^#define EFS_STATUS_PROBE_MS .+$', cli, re.M).group()
code = r'''
#include "efs/raft.h"
#include "efs/kv_snap.h"
#include "efs/kv_lsm.h"
#include "efs/protocol.h"
#include "kv_lsm_internal.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#define SNAP_IMP_IDLE 0
#define HOST_QUERY_MEMTABLE (64ull<<20)
#define host_read_mark_all() ((void)0)
struct efs_raft { uint64_t applied, commit; int pending; };
struct host_group {
    uint8_t group;
    int hosted, retired, kv_incomplete, import_state, import_dirty, import_block;
    struct efs_raft *r;
};
struct efs_raft_host {
    pthread_mutex_t mu, snap_mu;
    int running, snap_batch, failed;
    struct efs_kv *kv;
    struct host_group g;
};
static struct efs_raft_host host, *g_host = &host;
static int stopping, walks, mode;
enum { NORMAL, ADVANCE, TOO_WIDE, PARTIAL, STOP };
static int server_stop_requested(void) { return stopping; }
static int host_accepting(const struct efs_raft_host *h) { return h->running; }
static int host_store_failed(const struct efs_raft_host *h) { return h->failed; }
static struct host_group *group_slot(struct efs_raft_host *h, uint8_t group)
{ return h->g.group == group ? &h->g : NULL; }
int efs_raft_resync_pending(const struct efs_raft *r) { return r->pending; }
uint64_t efs_raft_applied(const struct efs_raft *r) { return r->applied; }
uint64_t efs_raft_commit(const struct efs_raft *r) { return r->commit; }
void efs_telemetry_log(int level, const char *fmt, ...) { (void)level; (void)fmt; }
static int walk(struct efs_kv_lsm_snapshot *, const uint8_t *, uint32_t,
                const uint8_t *, uint32_t,
                int (*)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *);
#define efs_kv_lsm_snapshot_scan walk
''' + digest + r'''
#undef efs_kv_lsm_snapshot_scan
static void put(unsigned shard, unsigned id, const char *value)
{
    uint8_t key[] = {shard >> 8, shard, 2, id};
    if (value) assert(!efs_kv_put(host.kv,key,sizeof(key),(const uint8_t *)value,strlen(value)));
    else assert(!efs_kv_del(host.kv,key,sizeof(key)));
}
static int walk(struct efs_kv_lsm_snapshot *snap, const uint8_t *prefix, uint32_t plen,
                const uint8_t *start, uint32_t slen,
                int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *user)
{
    struct kv_lsm *l = host.kv->ctx;
    walks++;
    if (mode == TOO_WIDE && plen == 1 && !prefix[0]) return EFS_ERR_BUSY;
    if (mode == ADVANCE) {
        /* Check both locks are free before changing the live store. */
        mode = NORMAL;
        assert(!pthread_mutex_trylock(&host.mu));
        /* A background flush can briefly publish a new segment. */
        int held = 0;
        for (int i=0; i<200 && !held; i++) {
            held = !pthread_rwlock_trywrlock(&l->view_rw);
            if (!held) usleep(1000);
        }
        assert(held);
        pthread_rwlock_unlock(&l->view_rw);
        put(1, 1, "changed");
        put(1, 250, "new");
        host.g.r->applied++;
        host.g.r->commit++;
        pthread_mutex_unlock(&host.mu);
        assert(!efs_kv_lsm_flush(host.kv));
        assert(!efs_kv_lsm_compact(host.kv));
        struct efs_msg_kv_digest req = {.kind=EFS_KV_DIGEST_POSITION_ONLY};
        struct efs_msg_kv_digest_reply out;
        server_raft_host_kv_digest(&req,&out);
        assert(!out.rc && out.applied == 21 && out.commit == 23 && !out.keys);
        req.kind = 2;
        server_raft_host_kv_digest(&req,&out);
        assert((int)out.rc == EFS_ERR_BUSY && !out.keys);
    }
    if (mode == STOP) stopping = 1;
    int rc = efs_kv_lsm_snapshot_scan(snap,prefix,plen,start,slen,cb,user);
    return mode == PARTIAL && plen == 1 ? EFS_ERR_BUSY : rc;
}

static void *try_busy(void *ctx)
{
    struct efs_kv_lsm_snapshot *snap = NULL;
    assert(efs_kv_lsm_snapshot_try_pin(ctx,HOST_QUERY_MEMTABLE,&snap) == EFS_ERR_AGAIN && !snap);
    return NULL;
}

static void check_tail(void)
{
    /* Overlapping immutable, active and pending tables, including a
     * tombstone. The read-only pin must leave the live tables alone. */
    struct kv_lsm *l = calloc(1,sizeof(*l));
    struct efs_kv kv = {host.kv->ops,l};
    struct efs_kv_lsm_snapshot *snap = NULL;
    assert(l && !pthread_rwlock_init(&l->view_rw,NULL));
    pthread_t reader;
    assert(!pthread_rwlock_wrlock(&l->view_rw));
    assert(!pthread_create(&reader,NULL,try_busy,&kv));
    assert(!pthread_join(reader,NULL));
    pthread_rwlock_unlock(&l->view_rw);
    l->imm = calloc(1,sizeof(*l->imm));
    assert(l->imm);
    const uint8_t a='a', b='b', c='c', d='d';
    assert(!kv_mtab_set(&l->imm->mt,KV_OP_PUT,&a,1,&a,1));
    assert(!kv_mtab_set(&l->imm->mt,KV_OP_PUT,&c,1,&c,1));
    assert(!kv_mtab_set(&l->mt,KV_OP_PUT,&b,1,&b,1));
    assert(!kv_mtab_set(&l->mt,KV_OP_PUT,&a,1,&b,1));
    assert(!kv_mtab_set(&l->pending_mt,KV_OP_PUT,&a,1,&d,1));
    assert(!kv_mtab_set(&l->pending_mt,KV_OP_DEL,&c,1,NULL,0));
    assert(efs_kv_lsm_snapshot_try_pin(&kv,1,&snap)==EFS_ERR_BUSY && !snap);
    assert(!efs_kv_lsm_snapshot_try_pin(&kv,HOST_QUERY_MEMTABLE,&snap));
    assert(l->pending_mt.n==2 && l->mt.n==2 && l->imm->mt.n==2);
    kv_mtab_clear(&l->pending_mt); kv_mtab_clear(&l->mt); kv_mtab_clear(&l->imm->mt);
    free(l->imm);
    pthread_rwlock_destroy(&l->view_rw);
    free(l);
    uint32_t len=1;
    uint8_t val=0;
    assert(!efs_kv_lsm_snapshot_get(snap,&a,1,&val,&len) && val==d);
    assert(!efs_kv_lsm_snapshot_get(snap,&b,1,&val,&len) && val==b);
    assert(efs_kv_lsm_snapshot_get(snap,&c,1,&val,&len)==EFS_ERR_NOT_FOUND);
    efs_kv_lsm_snapshot_release(snap);
}

''' + probe + r'''
static int wait_ms;
static int parse_host_port(const char *arg, char *name, size_t n, uint16_t *port)
{ (void)arg; (void)n; name[0]=0; *port=1; return 0; }
int efs_connect_declared(const char *name, uint16_t port)
{ (void)name; (void)port; return dup(STDOUT_FILENO); }
int efs_set_recv_timeout(int fd,int ms) { (void)fd; wait_ms=ms; return 0; }
int efs_set_send_timeout(int fd,int ms) { (void)fd; assert(ms==EFS_IO_TIMEOUT_MS); return 0; }
static int send_recv(int fd, uint8_t type, const void *p, uint32_t n, uint8_t *t, void **r, uint32_t *size)
{
    (void)fd; (void)p; (void)n; assert(type==EFS_MSG_KV_DIGEST);
    *t=EFS_MSG_KV_DIGEST_REPLY; *size=sizeof(struct efs_msg_kv_digest_reply);
    *r=calloc(1,*size); assert(*r); return 0;
}
''' + command + r'''
int main(int argc,char **argv)
{
    assert(argc==2);
    char *args[] = {"member:1","0","position"};
    assert(!cmd_kvdigest(2,args) && wait_ms>=120000);
    assert(!cmd_kvdigest(3,args) && wait_ms==EFS_STATUS_PROBE_MS);
    struct efs_kv_lsm_cfg cfg = {.sync_mode=EFS_KV_LSM_NOSYNC};
    host.kv=efs_kv_lsm_open(argv[1],&cfg);
    assert(host.kv && !pthread_mutex_init(&host.mu,NULL) && !pthread_mutex_init(&host.snap_mu,NULL));
    host.running=1;
    struct efs_raft raft={20,22,0};
    host.g=(struct host_group){.hosted=1, .r=&raft};
    check_tail();
    for (int i=0; i<60; i++) put(1,i,"base");
    put(2,0,"other"); put(4095,1,"high"); put(0xffff,0,"local");
    assert(!efs_kv_lsm_flush(host.kv));
    put(1,0,NULL); put(1,1,"newer");
    struct efs_msg_kv_digest req={.kind=2,.after_len=4,.after={0,1,2,2}};
    struct efs_msg_kv_digest_reply out, prior={.applied=20,.commit=22};
    struct kvd_scan old={.out=&prior,.req=&req};
    assert(!efs_kv_scan(host.kv,kvd_cb,&old) && prior.keys==60 && prior.more);
    mode=TOO_WIDE;
    server_raft_host_kv_digest(&req,&out);
    assert(!memcmp(&prior,&out,sizeof(out)) && walks==16+128);
    mode=ADVANCE;
    server_raft_host_kv_digest(&req,&out);
    assert(!memcmp(&prior,&out,sizeof(out)));
    server_raft_host_kv_digest(&req,&out);
    assert(!out.rc && out.keys==61 && out.applied==21 && out.commit==23);
    mode=PARTIAL;
    server_raft_host_kv_digest(&req,&out);
    assert((int)out.rc==EFS_ERR_BUSY && !out.keys && !out.nlisted && !out.nkinds);
    mode=STOP;
    server_raft_host_kv_digest(&req,&out);
    assert((int)out.rc==EFS_ERR_BUSY && !out.keys);
    mode=NORMAL; stopping=0; walks=0;
    int *guards[]={&host.g.import_block,&host.g.import_dirty,&host.g.import_state,
                   &host.snap_batch,&host.g.kv_incomplete,&raft.pending};
    for(unsigned i=0;i<sizeof(guards)/sizeof(guards[0]);i++) {
        *guards[i]=1;
        server_raft_host_kv_digest(&req,&out);
        assert((int)out.rc==EFS_ERR_BUSY && !out.keys && !walks);
        *guards[i]=0;
    }
    host.failed=1;
    server_raft_host_kv_digest(&req,&out);
    assert((int)out.rc==EFS_ERR_IO && !walks);
    host.failed=0; host.g.retired=1;
    server_raft_host_kv_digest(&req,&out);
    assert((int)out.rc==EFS_ERR_NOT_FOUND && !walks);
    host.g.retired=0; req.group=256;
    server_raft_host_kv_digest(&req,&out);
    assert((int)out.rc==EFS_ERR_NOT_FOUND && !walks);
    host.g.group=req.group=2;
    server_raft_host_kv_digest(&req,&out);
    assert(!out.rc && out.keys==1 && out.group==2 && walks==16);
    efs_kv_lsm_close(host.kv);
    pthread_mutex_destroy(&host.mu); pthread_mutex_destroy(&host.snap_mu);
    puts("K136 pinned digest: positions, live apply, compaction, import, shutdown, limits and timeouts PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k136-live-') as d:
    p = Path(d)/'live.c'
    p.write_text(code)
    flags = ['-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-O2', '-Wall', '-Wextra',
             '-DBLAKE3_USE_NEON=0', '-DBLAKE3_NO_SSE2', '-DBLAKE3_NO_SSE41',
             '-DBLAKE3_NO_AVX2', '-DBLAKE3_NO_AVX512']
    flags += ['-I'+str(root/directory) for directory in ('include','src/kv','src/common','deps/blake3')]
    units = ['src/kv/kv_'+name+'.c' for name in ('lsm','compact','wal','seg','key')]
    units += ['src/common/checksum.c'] + ['deps/blake3/blake3'+name+'.c' for name in ('','_dispatch','_portable')]
    binary = p.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC','cc')) + flags + [str(p)] +
                   [str(root/u) for u in units] + ['-o',str(binary)],check=True)
    subprocess.run([str(binary),str(Path(d)/'db')],check=True,timeout=15)
