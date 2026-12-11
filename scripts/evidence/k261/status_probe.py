#!/usr/bin/env python3
"""K261: count and time the fragment PUT's ticket STATUS. Patches a SCRATCH export, never the checkout.

usage: status_probe.py TREE        (TREE = `git archive HEAD` unpacked; refuses a Git checkout)
Each efsd prints cumulative "K261P name=count/mean_us ..." lines; the last one is the total.
Switches, member environment, measurement only, both UNSAFE as product behaviour:
  EFS_K261_SKIP=1      the storage member skips the STATUS check (upper bound of any fix).
  EFS_K261_FOLLOWER=1  a member that hosts the lane group answers STATUS itself with a follower ReadIndex
                       instead of forwarding the whole request to the lane leader.
  EFS_K261_NOGUARD=1   the per-session storage guard is released before the store, not after it.
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
assert not (tree / '.git').exists(), 'scratch export only'

NAMES = 'put hash status guard slock store local fwdout served follower connwait rpc admit_local admit_served admit_follower owner_remote not_ok poolbusy dial noconn nobudget rpcfail remrc poolfail pooldown'.split()
ENUM = ','.join('K_' + n for n in NAMES)
# A forwarded check's request on the wire: one ticket, or since K261 a batch of them (tag 116).
ASKS = '(cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS||cmd[0]==116)'

COMMON = '''
#include <time.h>
enum {%s,K_N};
extern uint64_t k261_n[K_N],k261_ns[K_N],k261_rc[64];
static inline uint64_t k261_now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000ull+(uint64_t)t.tv_nsec;}
static inline void k261_add(int i,uint64_t t0){__atomic_add_fetch(&k261_n[i],1,__ATOMIC_RELAXED);if(t0)__atomic_add_fetch(&k261_ns[i],k261_now()-t0,__ATOMIC_RELAXED);}
static inline int k261_env(const char *name,int *c){int v=__atomic_load_n(c,__ATOMIC_ACQUIRE);if(v<0){v=getenv(name)!=NULL;__atomic_store_n(c,v,__ATOMIC_RELEASE);}return v;}
''' % ENUM

DEFS = '''
#include <pthread.h>
uint64_t k261_n[K_N],k261_ns[K_N],k261_rc[64];
/* efsd leaves with _exit(), so a thread prints the cumulative counters whenever they moved. */
static void *k261_print(void *arg){
    static const char *nm[K_N]={%s};
    uint64_t seen=0;(void)arg;
    for(;;){
        usleep(500000);
        uint64_t now=0;for(int i=0;i<K_N;i++)now+=__atomic_load_n(&k261_n[i],__ATOMIC_RELAXED);
        if(now==seen)continue;
        seen=now;
        fprintf(stderr,"K261P");
        for(int i=0;i<K_N;i++)fprintf(stderr," %%s=%%llu/%%.1f",nm[i],(unsigned long long)k261_n[i],k261_n[i]?k261_ns[i]/1e3/k261_n[i]:0.0);
        fprintf(stderr,"\\n");
        /* the code each refused check came back with, as -rc:count */
        fprintf(stderr,"K261RC");
        for(int i=0;i<64;i++)if(k261_rc[i])fprintf(stderr," %%d:%%llu",-i,(unsigned long long)k261_rc[i]);
        fprintf(stderr,"\\n");
    }
    return NULL;
}
__attribute__((constructor)) static void k261_start(void){pthread_t t;if(!pthread_create(&t,NULL,k261_print,NULL))pthread_detach(t);}
''' % ','.join('"%s"' % n for n in NAMES)


def sub(path, old, new):
    p = tree / path
    s = p.read_text()
    assert s.count(old) == 1, (path, s.count(old), old)
    p.write_text(s.replace(old, new))


U = 'src/server/put_upload.c'
sub(U, '#include "efs/telemetry.h"\n', '#include "efs/telemetry.h"\n' + COMMON + DEFS)
sub(U, '    int rc=put_upload(s,body,bytes,path_used);\n',
    '    uint64_t kt=k261_now();\n    int rc=put_upload(s,body,bytes,path_used);\n    k261_add(K_put,kt);\n')
sub(U, '    efs_hash(data,ticket.fragment_len,checksum);\n',
    '    uint64_t kh=k261_now();\n    efs_hash(data,ticket.fragment_len,checksum);\n    k261_add(K_hash,kh);\n')
sub(U, '    server_raft_host_submit(query,sizeof(query),&authority);\n',
    '''    static int kskip=-1;uint64_t ks=k261_now();
    if(k261_env("EFS_K261_SKIP",&kskip)){memset(&authority,0,sizeof(authority));authority.rc=EFS_OK;authority.salt=EFS_PUT_TICKET_ADMITTED;}
    else server_raft_host_submit(query,sizeof(query),&authority);
    k261_add(K_status,ks);if(authority.rc!=EFS_OK){k261_add(K_not_ok,0);__atomic_add_fetch(&k261_rc[(unsigned)(-authority.rc)&63],1,__ATOMIC_RELAXED);}
''')
sub(U, '    rc=server_put_stream_begin(s,ticket.id.client_uuid,ticket.id.session_epoch,\n        efs_kv_lane_shard(ticket.ino,ticket.ci%EFS_META_LANES),ticket.id.seq,&guard);\n',
    '    uint64_t kg=k261_now();\n    rc=server_put_stream_begin(s,ticket.id.client_uuid,ticket.id.session_epoch,\n        efs_kv_lane_shard(ticket.ino,ticket.ci%EFS_META_LANES),ticket.id.seq,&guard);\n    k261_add(K_guard,kg);\n    static int kng=-1;if(k261_env("EFS_K261_NOGUARD",&kng))server_put_session_end(&guard);\n')
sub(U, '    if(rc!=EFS_OK)return rc;\n    pthread_mutex_lock(&s->lock);\n',
    '    if(rc!=EFS_OK)return rc;\n    uint64_t kl=k261_now();\n    pthread_mutex_lock(&s->lock);\n    k261_add(K_slock,kl);\n')
sub(U, '        rc=efs_store_put(&store,&fid,data,ticket.fragment_len,ticket.checksums[fi]);\n',
    '        uint64_t kw=k261_now();\n        rc=efs_store_put(&store,&fid,data,ticket.fragment_len,ticket.checksums[fi]);\n        k261_add(K_store,kw);\n')

R = 'src/server/raft_host.c'
sub(R, 'static __thread struct host_fwd *host_submit_fwd;\n', 'static __thread struct host_fwd *host_submit_fwd;\n' + COMMON)
sub(R, '''        pc = !clen ? server_peer_read_conn_get(host, port) :
             host_submit_read_only(cmd,clen) ? server_peer_status_conn_get(host, port) :
                                               server_peer_conn_get(host, port);
''', '''        uint64_t kc=k261_now();
        pc = !clen ? server_peer_read_conn_get(host, port) :
             host_submit_read_only(cmd,clen) ? server_peer_status_conn_get(host, port) :
                                               server_peer_conn_get(host, port);
        if(clen && ASKS)k261_add(K_connwait,kc);
'''.replace('ASKS', ASKS))
sub(R, '    int bad = efs_conn_send_msg(pc, EFS_MSG_RAFT_MKFS, payload, plen) != 0 ||\n',
    '    uint64_t kr=k261_now();\n    int bad = efs_conn_send_msg(pc, EFS_MSG_RAFT_MKFS, payload, plen) != 0 ||\n')
sub(R, '''              rtype != EFS_MSG_RAFT_MKFS_REPLY || rlen < sizeof(*rep);
    /* Disarmed''', '''              rtype != EFS_MSG_RAFT_MKFS_REPLY || rlen < sizeof(*rep);
    if(clen && ASKS)k261_add(K_rpc,kr);
    /* Disarmed'''.replace('ASKS', ASKS))
sub(R, '            if(!host_hosts(h,group) || !authority.has || authority.role!=EFS_RAFT_LEADER) {\n',
    '''            static int kfol=-1;
            int kstatus=cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS;
            int kfollow=kstatus && k261_env("EFS_K261_FOLLOWER",&kfol) && host_hosts(h,group) && authority.has && authority.role!=EFS_RAFT_LEADER;
            if(!kfollow && (!host_hosts(h,group) || !authority.has || authority.role!=EFS_RAFT_LEADER)) {
''')
sub(R, '''                rc=host_remote_cmd(h,group,cmd,clen,out,hint);
                if(rc!=EFS_OK)out->rc=rc;
                return;
            }
''', '''                uint64_t kf=k261_now();
                rc=host_remote_cmd(h,group,cmd,clen,out,hint);
                if(kstatus)k261_add(K_fwdout,kf);
                if(rc!=EFS_OK)out->rc=rc;
                return;
            }
            if(kstatus) {
                k261_add(host_serving_forward?K_served:kfollow?K_follower:K_local,0);
                if(!host_hosts(h,efs_raft_shard_group(efs_kv_session_shard(ticket->id.client_uuid))))k261_add(K_owner_remote,0);
            }
''')
sub(R, '''        rc=cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS ?
            host_ticket_status_admit(h,admission,sizeof(admission),group,&hint,&ticket_read_covered):
            host_session_establish_admit(h,admission,sizeof(admission),group,&hint);
''', '''        uint64_t ka=k261_now();
        rc=cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS ?
            host_ticket_status_admit(h,admission,sizeof(admission),group,&hint,&ticket_read_covered):
            host_session_establish_admit(h,admission,sizeof(admission),group,&hint);
        if(cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS) {
            struct host_view kv;host_view_get(&h->gv,group,&kv);
            k261_add(host_serving_forward?K_admit_served:kv.role==EFS_RAFT_LEADER?K_admit_local:K_admit_follower,ka);
        }
''')
# Where a forwarded check fails: no connection, budget spent after getting one, send/reply, or the leader's own answer.
KS = 'if(clen && ' + ASKS + ')k261_add(K_%s,0);'
sub(R, '''    if (!pc) {
        rc = EFS_ERR_BUSY;
        goto out;
    }
''', '''    if (!pc) {
        ''' + KS % 'noconn' + '''
        rc = EFS_ERR_BUSY;
        goto out;
    }
''')
sub(R, '''        server_peer_conn_release(host, port, pc);
        rc = EFS_ERR_BUSY;
        goto out;
''', '''        server_peer_conn_release(host, port, pc);
        ''' + KS % 'nobudget' + '''
        rc = EFS_ERR_BUSY;
        goto out;
''')
sub(R, '''        server_peer_conn_drop(host, port, pc);
        rc = EFS_ERR_IO;
        goto out;
    }
    memcpy(rep, reply, sizeof(*rep));
''', '''        server_peer_conn_drop(host, port, pc);
        ''' + KS % 'rpcfail' + '''
        rc = EFS_ERR_IO;
        goto out;
    }
    memcpy(rep, reply, sizeof(*rep));
    if(rep->rc!=EFS_OK){''' + KS % 'remrc' + '''}
''')

# Acquiring a status connection, split: poolbusy = time asleep because every one is busy; dial = a new connection.
# connwait (above) is the whole acquisition, so connwait - poolbusy is the acquisition itself.
P = 'src/server/peer_pool.c'
sub(P, '#define EFS_PEER_DATA_CONNS 32\n', COMMON + '#define EFS_PEER_DATA_CONNS 32\n')
sub(P, '    pthread_cond_t *cv = &p->cv[cls];\n', '    pthread_cond_t *cv = &p->cv[cls];\n    uint64_t kbusy=0;\n')
sub(P, '            int wrc = pthread_cond_timedwait(cv, &p->lock, &ts);\n',
    '            uint64_t kw=k261_now();\n            int wrc = pthread_cond_timedwait(cv, &p->lock, &ts);\n            kbusy+=k261_now()-kw;\n')
sub(P, '            struct efs_conn *nc = peer_connect(h, pt, ar);\n',
    '            uint64_t kd=k261_now();\n            struct efs_conn *nc = peer_connect(h, pt, ar);\n            if(cls==PEER_STATUS)k261_add(K_dial,kd);\n')
sub(P, '        p->busy[free_s] = 1;\n        pthread_mutex_unlock(&p->lock);\n        return c;\n',
    '        p->busy[free_s] = 1;\n        pthread_mutex_unlock(&p->lock);\n        if(cls==PEER_STATUS)k261_add(K_poolbusy,k261_now()-kbusy);\n        return c;\n')

# The two ways an acquisition gives up: its budget ran out waiting on a busy pool, or the peer is marked down.
sub(P, '''    if (p->down_until_ms > now) {
        pthread_mutex_unlock(&p->lock);
''', '''    if (p->down_until_ms > now) {
        pthread_mutex_unlock(&p->lock);
        if(cls==PEER_STATUS)k261_add(K_pooldown,0);
''')
sub(P, '''            pthread_mutex_unlock(&p->lock);return NULL;
        }
''', '''            if(cls==PEER_STATUS)k261_add(K_poolfail,0);
            pthread_mutex_unlock(&p->lock);return NULL;
        }
''')
sub(P, '''            if(!wait_ms) { pthread_mutex_unlock(&p->lock);return NULL; }''',
    '''            if(!wait_ms) { if(cls==PEER_STATUS)k261_add(K_poolfail,0);pthread_mutex_unlock(&p->lock);return NULL; }''')
sub(P, '''            if (wrc == ETIMEDOUT) {
''', '''            if (wrc == ETIMEDOUT) {
                if(cls==PEER_STATUS)k261_add(K_poolfail,0);
''')

# ---- the mount (K332): why a chunk is uploaded again. Prints "K332 ..." cumulative lines to the mount log.
W = 'src/client/write.c'
SRC = 'slot replayspan replaystale steal reclaim flushjob refold'.split()
sub(W, '''static int dcache_put_now_budgeted(efs_ino_t ino, uint32_t ci, const uint8_t *chunk,
                          uint32_t chunk_size, uint64_t base_gen,
                          uint64_t snap_seq, uint32_t snap_end,
                          uint32_t delta_off, uint32_t delta_len,
                          const struct efs_chunk_entry *obs)
{
''', '''/* who asked for the upload */
enum {KS_slot,KS_replayspan,KS_replaystale,KS_steal,KS_reclaim,KS_flushjob,KS_refold,KS_N};
static __thread int k332_src;
/* per source: first upload of a chunk, again with the same bytes, again with different bytes; split by whole/span;
 * "part" = the earlier upload of this chunk ended short of the chunk's end. */
static uint64_t k332_c[KS_N][3][2],k332_part[KS_N],k332_err,k332_lost;
static struct {uint64_t key,sum;uint32_t end;} k332_t[1u<<20];
static pthread_mutex_t k332_mu[64]={[0 ... 63]=PTHREAD_MUTEX_INITIALIZER};
static void *k332_print(void *a){
    static const char *nm[KS_N]={''' + ','.join('"%s"' % n for n in SRC) + '''};
    static const char *cl[3]={"first","same","changed"};(void)a;
    for(;;){
        usleep(500000);
        char line[2048];int n=snprintf(line,sizeof(line),"K332");
        for(int s=0;s<KS_N;s++)for(int c=0;c<3;c++)for(int p=0;p<2;p++)if(k332_c[s][c][p])
            n+=snprintf(line+n,sizeof(line)-n," %s.%s.%s=%llu",nm[s],cl[c],p?"span":"whole",(unsigned long long)k332_c[s][c][p]);
        for(int s=0;s<KS_N;s++)if(k332_part[s])n+=snprintf(line+n,sizeof(line)-n," %s.after_partial=%llu",nm[s],(unsigned long long)k332_part[s]);
        for(int i=0;i<K5_N;i++)n+=snprintf(line+n,sizeof(line)-n," T_%s=%llu/%.1f",k5_nm[i],(unsigned long long)k5_n[i],k5_ns[i]/1e9);
        static double dsum;static long dn;
        uint64_t d=__atomic_load_n(&g_dcache.dirty_bytes,__ATOMIC_RELAXED);if(d){dsum+=d;dn++;}
        n+=snprintf(line+n,sizeof(line)-n," pipe_other_whole=%llu pipe_other_span=%llu pipe_pressure_whole=%llu pipe_pressure_span=%llu dirty_avg_MiB=%.1f",
            (unsigned long long)k5_pipe[0][0],(unsigned long long)k5_pipe[0][1],(unsigned long long)k5_pipe[1][0],(unsigned long long)k5_pipe[1][1],dn?dsum/dn/1048576:0.0);
        fprintf(stderr,"%s put_err=%llu resend_attempts=%llu replacements=%llu table_full=%llu\\n",line,
            (unsigned long long)k332_err,(unsigned long long)k332_resend,(unsigned long long)k332_replace,(unsigned long long)k332_lost);
    }
    return NULL;
}
static void k332_start(void){pthread_t t;if(!pthread_create(&t,NULL,k332_print,NULL))pthread_detach(t);}
static void k332_note(uint64_t ino,uint32_t ci,const uint8_t *cks,size_t n,uint32_t end,uint32_t size,int span){
    static pthread_once_t once=PTHREAD_ONCE_INIT;pthread_once(&once,k332_start);
    uint64_t key=((ino<<24)^ci)+1,sum=1469598103934665603ull;
    for(size_t i=0;i<n;i++)sum=(sum^cks[i])*1099511628211ull;
    uint32_t h=(uint32_t)((key*0x9E3779B97F4A7C15ull)>>44);
    for(int probe=0;probe<64;probe++){
        uint32_t at=(h+probe)&((1u<<20)-1);
        pthread_mutex_lock(&k332_mu[at&63]);
        uint64_t have=k332_t[at].key;
        if(!have||have==key){
            int cls=!have?0:k332_t[at].sum==sum?1:2;
            __atomic_add_fetch(&k332_c[k332_src][cls][!!span],1,__ATOMIC_RELAXED);
            if(have&&k332_t[at].end<size)__atomic_add_fetch(&k332_part[k332_src],1,__ATOMIC_RELAXED);
            k332_t[at].key=key;k332_t[at].sum=sum;k332_t[at].end=end;
            pthread_mutex_unlock(&k332_mu[at&63]);
            return;
        }
        pthread_mutex_unlock(&k332_mu[at&63]);
    }
    __atomic_add_fetch(&k332_lost,1,__ATOMIC_RELAXED);
}

static int dcache_put_now_budgeted(efs_ino_t ino, uint32_t ci, const uint8_t *chunk,
                          uint32_t chunk_size, uint64_t base_gen,
                          uint64_t snap_seq, uint32_t snap_end,
                          uint32_t delta_off, uint32_t delta_len,
                          const struct efs_chunk_entry *obs)
{
''')
sub(W, '''                                               span ? delta_len : 0, &ticket);
    efs_buf_free(parity, frag_len);
''', '''                                               span ? delta_len : 0, &ticket);
    k332_note((uint64_t)ino,ci,(const uint8_t *)checksums,sizeof(checksums),snap_end,chunk_size,span);
    if(rc!=EFS_OK)__atomic_add_fetch(&k332_err,1,__ATOMIC_RELAXED);
    efs_buf_free(parity, frag_len);
''')
sub(W, '''                return dcache_put_now_budgeted(ino, ci, chunk, chunk_size, base_gen,''',
    '''                k332_src=KS_refold;
                return dcache_put_now_budgeted(ino, ci, chunk, chunk_size, base_gen,''')
sub(W, '        int prc = dcache_put_now(ino, ci, copy, len, slot_bg, seq, send, doff,\n',
    '        k332_src=KS_slot;\n        int prc = dcache_put_now(ino, ci, copy, len, slot_bg, seq, send, doff,\n')
sub(W, '    rc = dcache_put_now(ino, ci, img, len, committed, seq, end, p.delta_off, p.delta_len,\n',
    '    k332_src=KS_replayspan;\n    rc = dcache_put_now(ino, ci, img, len, committed, seq, end, p.delta_off, p.delta_len,\n')
sub(W, '    rc = dcache_put_now(ino, ci, base, len, bg, seq, end, 0, 0,\n',
    '    k332_src=KS_replaystale;\n    rc = dcache_put_now(ino, ci, base, len, bg, seq, end, 0, 0,\n')
sub(W, '    snapshot.rc = dcache_put_now(job->ino, job->ci, copy,\n',
    '    k332_src=job->reclaim_take?KS_reclaim:KS_steal;\n    snapshot.rc = dcache_put_now(job->ino, job->ci, copy,\n')
sub(W, '        job->rc = dcache_put_now(job->ino, job->ci, job->flush_buf,\n',
    '        k332_src=KS_flushjob;\n        job->rc = dcache_put_now(job->ino, job->ci, job->flush_buf,\n')
# a second attempt inside one upload (refusal or lost reply), and a second placement of it
sub(W, '''        memset(quota, 0, sizeof(quota));
        *quota_mask = 0;
        struct efs_put_phase_token attempt_phase''', '''        if(attempt>1)__atomic_add_fetch(&k332_resend,1,__ATOMIC_RELAXED);
        memset(quota, 0, sizeof(quota));
        *quota_mask = 0;
        struct efs_put_phase_token attempt_phase''')
sub(W, '''        efs_put_snap_order = snap_order;
        struct efs_put_phase_token admit_phase''', '''        efs_put_snap_order = snap_order;
        if(placement)__atomic_add_fetch(&k332_replace,1,__ATOMIC_RELAXED);
        struct efs_put_phase_token admit_phase''')
# resend_attempts is declared with the other counters, which must precede their first use
sub(W, '/* Retries reuse the ticket: same object name, placement and bytes.\n',
    'static uint64_t k332_resend,k332_replace;\n/* Retries reuse the ticket: same object name, placement and bytes.\n')

# ---- where a write() spends its time, thread-seconds summed over the mount's life: T_name=calls/seconds
T = 'wcall admit trim pwait pflush preport upload ticket send bgreport abatch abtix'.split()
K5 = '''
#include <stdint.h>
#include <time.h>
enum {%s,K5_N};
extern uint64_t k5_n[K5_N],k5_ns[K5_N];
static inline uint64_t k5_now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000ull+(uint64_t)t.tv_nsec;}
static inline void k5_add(int i,uint64_t t0){__atomic_add_fetch(&k5_n[i],1,__ATOMIC_RELAXED);__atomic_add_fetch(&k5_ns[i],k5_now()-t0,__ATOMIC_RELAXED);}
''' % ','.join('K5_' + n for n in T)


def timed(path, name, stmt):
    sub(path, stmt, '    uint64_t k5_%s=k5_now();\n%s    k5_add(K5_%s,k5_%s);\n' % (name, stmt, name, name))


for f, after in (('src/client/efs_fuse/write.c', '#include "../rw_span.h"\n'),
                 ('src/client/efs_fuse/append.c', '#include "efs/busy_pace.h"\n'),
                 ('src/client/efs_fuse/ll_run.c', '#include "../reply_buffers.h"\n')):
    sub(f, after, after + K5)
sub(W, '#include <sys/stat.h>\n', '#include <sys/stat.h>\n' + K5 +
    'uint64_t k5_n[K5_N],k5_ns[K5_N];\n__thread int k5_in_pressure;\nstatic uint64_t k5_pipe[2][2];\nstatic const char *k5_nm[K5_N]={%s};\n' % ','.join('"%s"' % n for n in T))
timed('src/client/efs_fuse/ll_run.c', 'wcall', '    n = efs_fuse_write_buf(ino, bufv, off, fi);\n')
F = 'src/client/efs_fuse/write.c'
timed(F, 'admit', '    rc = fuse_write_admit_run(size, &waiter);\n')
timed(F, 'trim', '        efs_rdcache_trim();\n        efs_dcache_trim_metadata();\n')
sub(F, '        int wait_rc = efs_buf_pressure_wait(wait_deadline);\n',
    '        uint64_t k5w=k5_now();\n        int wait_rc = efs_buf_pressure_wait(wait_deadline);\n        k5_add(K5_pwait,k5w);\n')
A = 'src/client/efs_fuse/append.c'
sub(A, '    int rc = efs_dcache_flush_pressure_ino(ino);\n',
    '    uint64_t k5f=k5_now();\n    int rc = efs_dcache_flush_pressure_ino(ino);\n    k5_add(K5_pflush,k5f);\n')
sub(A, '        int rr = efs_client_report_pressure_ino(ino);\n',
    '        uint64_t k5r=k5_now();\n        int rr = efs_client_report_pressure_ino(ino);\n        k5_add(K5_preport,k5r);\n')
timed(W, 'upload', '    rc = dcache_put_now_budgeted(ino, ci, chunk, chunk_size, base_gen,\n                                  snap_seq, snap_end, delta_off, delta_len, obs);\n')
timed(W, 'ticket', '        rc = efs_client_put_admit(ino, chunk_index, nodes, checksums, frag_len,\n                                  delta_off, delta_len, ticket);\n')
timed(W, 'send', '        rc = put_fragments_parallel_run(ticket, fragments, &quota_mask, ack_seq, ack_epoch,\n                                        ack_pos, &away_mask, &own);\n')
# the ticket admission batch RPC: T_abatch=batches/seconds, T_abtix=tickets in them
O = 'src/client/put_ticket_owner.c'
sub(O, 'static __thread struct efs_put_admit_cohort *tl_cohort;\n', K5 + 'static __thread struct efs_put_admit_cohort *tl_cohort;\n')
sub(O, '            rc = efs_client_rpc_put_ticket_batch(batch, n, 0, &mask);\n',
    '            uint64_t k5a=k5_now();\n            rc = efs_client_rpc_put_ticket_batch(batch, n, 0, &mask);\n            k5_add(K5_abatch,k5a);\n'
    '            __atomic_add_fetch(&k5_n[K5_abtix],n,__ATOMIC_RELAXED);\n')
timed(W, 'bgreport', '        (void)efs_client_report_dirty_ino(ino, 0);\n')

# ---- who put each chunk into the flush pipeline: a pressure drain, or anything else (fsync, close, recall)
sub(W, '    j->flush_put = 1;\n', '    __atomic_add_fetch(&k5_pipe[!!k5_in_pressure][dlen>0],1,__ATOMIC_RELAXED);\n    j->flush_put = 1;\n')
sub(A, 'static int pressure_flush_locked(efs_ino_t ino)\n{\n', 'extern __thread int k5_in_pressure;\nstatic int pressure_flush_locked(efs_ino_t ino)\n{\n    k5_in_pressure=1;\n')
sub(A, '    k5_add(K5_pflush,k5f);\n', '    k5_add(K5_pflush,k5f);\n    k5_in_pressure=0;\n')
# ---- what a writer is short of each time it goes to sleep for room (sampled under the pool's lock)
B = 'src/client/bufpool.c'
sub(B, '''        return EFS_ERR_IO;
    pthread_mutex_lock(&g_bp_mu);
    for (;;) {
        efs_wait_moved(&w->wait, w->moved_ms);
''', '''        return EFS_ERR_IO;
    pthread_mutex_lock(&g_bp_mu);
    {
        /* [head?][short of bytes?][short of the 8 MiB metadata limit?] */
        static uint64_t n,c[2][2][2],live,resv,meta;
        int head=pressure_head_locked()==w;
        int sb=!(g_live+g_reserved+w->bytes<=g_hard);
        int sm=!(g_metadata+g_meta_reserved+w->metadata<=(8ull<<20));
        c[head][sb][sm]++;live+=g_live;resv+=g_reserved;meta+=g_metadata+g_meta_reserved;
        if(!(++n&0xfff))fprintf(stderr,"K5BP sleeps=%llu head_bytes=%llu head_meta=%llu head_both=%llu head_room=%llu "
            "behind_bytes=%llu behind_meta=%llu behind_both=%llu behind_room=%llu hard_MiB=%llu live_MiB=%.1f reserved_MiB=%.1f meta_KiB=%.0f\\n",
            (unsigned long long)n,(unsigned long long)c[1][1][0],(unsigned long long)c[1][0][1],(unsigned long long)c[1][1][1],(unsigned long long)c[1][0][0],
            (unsigned long long)c[0][1][0],(unsigned long long)c[0][0][1],(unsigned long long)c[0][1][1],(unsigned long long)c[0][0][0],
            (unsigned long long)(g_hard>>20),(double)live/n/1048576,(double)resv/n/1048576,(double)meta/n/1024);
    }
    for (;;) {
        efs_wait_moved(&w->wait, w->moved_ms);
''')

print('patched', tree)
