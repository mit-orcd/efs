"""Add observer timestamps to admission requests only in a private archive.

Run after ior-rpc-split/server_probe.py. No payload, reply, Raft log or KV
format changes. The observations are per-thread until the handler completes,
then saved once on process exit. Entry and exit share the handler clock.
"""
from pathlib import Path

TIMES = ('begin session0 proposal0 hold0 lock0 lock1 append0 append1 held_end '
         'sync0 sync1 relock1 verdict0 applied proof0 proof1 finish').split()
COUNTERS = ('owner_ns ri_ns session_get_ns owner_remote_ns ri_start_ns ri_lock_ns '
            'ri_queue_sleep_ns ri_quorum_sleep_ns ri_apply_sleep_ns '
            'owner_calls ri_calls session_get_calls owner_remote_calls ri_sleeps '
            'ri_ready_sleep_ns ri_apply_sleeps proof_session_ns proof_ticket_ns shards spins').split()
HEADER = r'''
#include "efs/byteorder.h"
#define SUB_CAP 65536u
enum { @TIMES@, SUB_STAMPS };
struct sub_record {
    uint64_t stamp[SUB_STAMPS], extra[@COUNT@], idx, term;
    unsigned char id[28];
    unsigned group, n, ready;
};
static struct sub_record sub_records[SUB_CAP];
static unsigned sub_next;
static __thread struct sub_record *sub_cur;
static inline uint64_t sub_now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC,&ts);
    return (uint64_t)ts.tv_sec*1000000000ull+ts.tv_nsec;
}
#define SUB_MARK(key) do { if(sub_cur)sub_cur->stamp[SUB_##key]=sub_now(); } while(0)
static inline int sub_session(void)
{
    return sub_cur && sub_cur->stamp[SUB_session0] && !sub_cur->stamp[SUB_proposal0];
}
static inline void sub_add(unsigned i,uint64_t ns)
{
    if (sub_cur && i<@COUNT@) sub_cur->extra[i]+=ns;
}
void sub_start_capture(const uint8_t *);
void sub_stop_capture(uint64_t,uint64_t,uint64_t);
void sub_start_capture(const uint8_t *p)
{
    const unsigned k=__atomic_fetch_add(&sub_next,1,__ATOMIC_RELAXED);
    sub_cur=k<SUB_CAP ? &sub_records[k] : NULL;
    if(!sub_cur)return;
    const int batch=p[1]==EFS_MD_CMD_PUT_TICKET_ADMIT_BATCH;
    sub_cur->group=p[0];
    sub_cur->n=batch?efs_load_be16(p+2):1;
    memcpy(sub_cur->id,p+(batch?4:2),sizeof(sub_cur->id));
}
void sub_stop_capture(uint64_t begin,uint64_t end,uint64_t idx)
{
    if(!sub_cur)return;
    sub_cur->stamp[SUB_begin]=begin;
    sub_cur->stamp[SUB_finish]=end;
    sub_cur->idx=idx;
    __atomic_store_n(&sub_cur->ready,1,__ATOMIC_RELEASE);
    sub_cur=NULL;
}
__attribute__((destructor)) static void sub_output(void)
{
    const unsigned n=__atomic_load_n(&sub_next,__ATOMIC_ACQUIRE);
    if(!n)return;
    FILE *f=fopen("admit-submit.tsv","wx");
    if(!f){perror("admit-submit.tsv");return;}
    fputs("uuid\tepoch\tseq\tn\tgroup\tidx\tterm\t@FIELDS@\n",f);
    if(n>SUB_CAP)fputs("overflow\n",f);
    for(unsigned i=0;i<n && i<SUB_CAP;i++){
        const struct sub_record *r=&sub_records[i];
        if(!__atomic_load_n(&r->ready,__ATOMIC_ACQUIRE)){fputs("incomplete\n",f);continue;}
        fprintf(f,"%016llx%016llx\t%u\t%llu\t%u\t%u\t%llu\t%llu",
                (unsigned long long)efs_load_be64(r->id),(unsigned long long)efs_load_be64(r->id+8),
                (unsigned)efs_load_be32(r->id+16),(unsigned long long)efs_load_be64(r->id+20),
                r->n,r->group,(unsigned long long)r->idx,(unsigned long long)r->term);
        for(unsigned k=0;k<SUB_STAMPS;k++)fprintf(f,"\t%llu",(unsigned long long)r->stamp[k]);
        for(unsigned k=0;k<@COUNT@;k++)fprintf(f,"\t%llu",(unsigned long long)r->extra[k]);
        fputc('\n',f);
    }
    if(fclose(f))perror("admit-submit.tsv close");
}
'''
HEADER = (HEADER.replace('@TIMES@', ', '.join('SUB_'+k for k in TIMES))
          .replace('@COUNT@',str(len(COUNTERS))).replace('@FIELDS@',r'\t'.join(TIMES+COUNTERS)))


def replace(text, old, new):
    if text.count(old)!=1:
        raise ValueError('Check source before applying observation at '+old[:70])
    return text.replace(old,new)


def edit_host(s):
    def edit(old,new,within=None):
        nonlocal s
        if within:
            left=s.index(within)
            right=s.index('\n}',left)
            s=s[:left]+replace(s[left:right],old,new)+s[right:]
        else:
            s=replace(s,old,new)

    edit('#define HOST_HB_TICKS', HEADER+'\n#define HOST_HB_TICKS')
    batch='static void host_put_ticket_batch_submit('
    single='void server_raft_host_submit(const uint8_t *payload'
    propose='static int host_propose_impl('
    wait='static int host_propose_wait_idx_impl('

    edit('    for(i=0;i<n;i++) {','    SUB_MARK(session0);\n    for(i=0;i<n;i++) {',batch)
    edit('    rc=host_propose_wait_idx(h,group,cmd,clen,&hint,&idx);',
         '''    sub_add(18,ns);
    SUB_MARK(proposal0);
    rc=host_propose_wait_idx(h,group,cmd,clen,&hint,&idx);
    SUB_MARK(proof0);''',batch)
    edit('            int one=efs_session_accept(','''            uint64_t sub_a=sub_cur?sub_now():0;
            int one=efs_session_accept(''',batch)
    edit('            uint32_t state=0;', '''            if(sub_cur)sub_add(16,sub_now()-sub_a);
            uint32_t state=0;''',batch)
    edit('                one=efs_put_ticket_get(h->kv,&tickets[i],&state);', '''                if(sub_cur)sub_a=sub_now();
                one=efs_put_ticket_get(h->kv,&tickets[i],&state);
                if(sub_cur)sub_add(17,sub_now()-sub_a);''',batch)
    edit('    out->rc=rc;out->salt=', '    SUB_MARK(proof1);\n    out->rc=rc;out->salt=',batch)

    edit('        uint8_t ticket_read_covered=0;', '''        uint8_t ticket_read_covered=0;
        SUB_MARK(session0);''',single)
    edit('        if(cmd[0]!=EFS_MD_REQ_PUT_TICKET_STATUS)\n            rc=host_propose_wait_idx(h,group,cmd,clen,&hint,&idx);',
         '''        sub_add(18,1);
        SUB_MARK(proposal0);
        if(cmd[0]!=EFS_MD_REQ_PUT_TICKET_STATUS)
            rc=host_propose_wait_idx(h,group,cmd,clen,&hint,&idx);
        SUB_MARK(proof0);''', single)
    edit('            if(proof==EFS_OK)proof=efs_session_accept(h->kv,shard,ticket->id.client_uuid,ticket->id.session_epoch);',
         '''            uint64_t sub_a=sub_cur?sub_now():0;
            if(proof==EFS_OK)proof=efs_session_accept(h->kv,shard,ticket->id.client_uuid,ticket->id.session_epoch);
            if(sub_cur){sub_add(16,sub_now()-sub_a);sub_a=sub_now();}''', single)
    edit('            } else if(proof==EFS_OK)proof=efs_put_ticket_get(h->kv,ticket,&state);',
         '''            } else if(proof==EFS_OK)proof=efs_put_ticket_get(h->kv,ticket,&state);
            if(sub_cur)sub_add(17,sub_now()-sub_a);''',single)
    edit('        out->rc=rc;out->salt=rc==EFS_OK?salt:0;out->index=idx;\n        out->leader_hint=hint;return;',
         '''        SUB_MARK(proof1);
        out->rc=rc;out->salt=rc==EFS_OK?salt:0;out->index=idx;
        out->leader_hint=hint;return;''',single)
    edit('        int nested=efs_raft_disk_sync_depth(h->disk)>0;', '''        SUB_MARK(hold0);
        int nested=efs_raft_disk_sync_depth(h->disk)>0;''',propose)
    edit('    pthread_mutex_lock(&h->mu);\n    if (wp0) {', '''    SUB_MARK(lock0);
    pthread_mutex_lock(&h->mu);
    SUB_MARK(lock1);
    if (wp0) {''',propose)
    edit('            rc = efs_raft_propose_local(r, cmd, clen, idx);', '''            SUB_MARK(append0);
            rc = efs_raft_propose_local(r, cmd, clen, idx);
            SUB_MARK(append1);''',propose)
    edit('            propose_q_sub();\n            if (quiet == 1', '''            SUB_MARK(held_end);
            propose_q_sub();
            if (quiet == 1''',propose)
    edit('                rc = efs_raft_disk_sync_release_wait(h->disk);', '''                sub_add(19,spins);
                SUB_MARK(sync0);
                rc = efs_raft_disk_sync_release_wait(h->disk);
                SUB_MARK(sync1);''',propose)
    edit('                if (rc == EFS_OK) {\n                    pthread_mutex_lock(&h->mu);', '''                if (rc == EFS_OK) {
                    pthread_mutex_lock(&h->mu);
                    SUB_MARK(relock1);''',propose)
    edit('    if (idx_out)\n        *idx_out = idx;', '''    if (idx_out)
        *idx_out = idx;
    if(sub_cur)sub_cur->term=term;
    SUB_MARK(verdict0);''',wait)
    edit('    rc = host_wait_applied_own(h, group, idx, hint);', '''    rc = host_wait_applied_own(h, group, idx, hint);
    SUB_MARK(applied);''','static int host_wait_verdict(')
    return s


def instrument_submit():
    if Path('.git').exists():
        raise SystemExit('A private unpacked source tree is required')
    h=Path('src/server/handler.c')
    r=Path('src/server/raft_host.c')
    s=replace(h.read_text(),'#define ADMIT_SERVER_CAP', '''extern void sub_start_capture(const uint8_t *);
extern void sub_stop_capture(uint64_t,uint64_t,uint64_t);
#define ADMIT_SERVER_CAP''')
    s=replace(s,'                uint64_t begin = admit_arrival ?', '''                if(admit_arrival)sub_start_capture(payload);
                uint64_t begin = admit_arrival ?''')
    s=replace(s,'                if (admit_arrival) admit_elapsed = admit_server_now() - begin;', '''                if (admit_arrival) {
                    uint64_t finish=admit_server_now();
                    admit_elapsed=finish-begin;
                    sub_stop_capture(begin,finish,r.index);
                }''')
    r.write_text(edit_host(r.read_text()))
    h.write_text(s)


if __name__=='__main__':
    instrument_submit()
