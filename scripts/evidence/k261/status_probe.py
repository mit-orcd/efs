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

NAMES = 'put hash status guard slock store local fwdout served follower connwait rpc admit_local admit_served admit_follower owner_remote not_ok'.split()
ENUM = ','.join('K_' + n for n in NAMES)

COMMON = '''
#include <time.h>
enum {%s,K_N};
extern uint64_t k261_n[K_N],k261_ns[K_N];
static inline uint64_t k261_now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000ull+(uint64_t)t.tv_nsec;}
static inline void k261_add(int i,uint64_t t0){__atomic_add_fetch(&k261_n[i],1,__ATOMIC_RELAXED);if(t0)__atomic_add_fetch(&k261_ns[i],k261_now()-t0,__ATOMIC_RELAXED);}
static inline int k261_env(const char *name,int *c){int v=__atomic_load_n(c,__ATOMIC_ACQUIRE);if(v<0){v=getenv(name)!=NULL;__atomic_store_n(c,v,__ATOMIC_RELEASE);}return v;}
''' % ENUM

DEFS = '''
#include <pthread.h>
uint64_t k261_n[K_N],k261_ns[K_N];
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
    k261_add(K_status,ks);if(authority.rc!=EFS_OK)k261_add(K_not_ok,0);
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
        if(clen && cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS)k261_add(K_connwait,kc);
''')
sub(R, '    int bad = efs_conn_send_msg(pc, EFS_MSG_RAFT_MKFS, payload, plen) != 0 ||\n',
    '    uint64_t kr=k261_now();\n    int bad = efs_conn_send_msg(pc, EFS_MSG_RAFT_MKFS, payload, plen) != 0 ||\n')
sub(R, '''              rtype != EFS_MSG_RAFT_MKFS_REPLY || rlen < sizeof(*rep);
    /* Disarmed''', '''              rtype != EFS_MSG_RAFT_MKFS_REPLY || rlen < sizeof(*rep);
    if(clen && cmd[0]==EFS_MD_REQ_PUT_TICKET_STATUS)k261_add(K_rpc,kr);
    /* Disarmed''')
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
print('patched', tree)
