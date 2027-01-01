"""Add observer timestamps to admission requests only in a private archive.

Run after ior-rpc-split/server_probe.py. No payload, reply, Raft log or KV
format changes. The observations are per-thread until the handler completes,
then saved once on process exit. Entry and exit share the handler clock.
"""
from pathlib import Path

TIMES = 'begin session0 proposal0 proof0 proof1 finish'.split()
COUNTERS = ('owner_ns ri_ns session_get_ns owner_remote_ns '
            'owner_calls ri_calls session_get_calls owner_remote_calls '
            'proof_session_ns proof_ticket_ns shards proof_session_calls proof_ticket_calls post_read_calls bit_calls').split()
HEADER = r'''
#include "efs/byteorder.h"
#define SUB_CAP 65536u
enum { @TIMES@, SUB_STAMPS };
enum { @COUNTERS@ };
struct sub_record {
    uint64_t stamp[SUB_STAMPS], extra[@COUNT@], idx;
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
static void sub_owner_end(uint64_t *begin)
{
    if(*begin){
        sub_add(SUB_owner_ns,sub_now()-*begin);
        sub_add(SUB_owner_calls,1);
    }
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
    fputs("uuid\tepoch\tseq\tn\tgroup\tidx\t@FIELDS@\n",f);
    if(n>SUB_CAP)fputs("overflow\n",f);
    for(unsigned i=0;i<n && i<SUB_CAP;i++){
        const struct sub_record *r=&sub_records[i];
        if(!__atomic_load_n(&r->ready,__ATOMIC_ACQUIRE)){fputs("incomplete\n",f);continue;}
        fprintf(f,"%016llx%016llx\t%u\t%llu\t%u\t%u\t%llu",
                (unsigned long long)efs_load_be64(r->id),(unsigned long long)efs_load_be64(r->id+8),
                (unsigned)efs_load_be32(r->id+16),(unsigned long long)efs_load_be64(r->id+20),
                r->n,r->group,(unsigned long long)r->idx);
        for(unsigned k=0;k<SUB_STAMPS;k++)fprintf(f,"\t%llu",(unsigned long long)r->stamp[k]);
        for(unsigned k=0;k<@COUNT@;k++)fprintf(f,"\t%llu",(unsigned long long)r->extra[k]);
        fputc('\n',f);
    }
    if(fclose(f))perror("admit-submit.tsv close");
}
'''
HEADER = (HEADER.replace('@TIMES@', ', '.join('SUB_'+k for k in TIMES))
          .replace('@COUNTERS@', ', '.join('SUB_'+k for k in COUNTERS))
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
    owner='static int host_session_owner_get('
    lookup='static int host_session_get_covered('
    # Include the complete local and remote paths in this outer counter.
    edit('\n{','''\n{
    uint64_t sub_a __attribute__((cleanup(sub_owner_end))) = sub_session()?sub_now():0;''',owner)
    edit('    int rc=host_ask_leader(h,owner,query,len,&reply);','''    uint64_t sub_b=sub_session()?sub_now():0;
    int rc=host_ask_leader(h,owner,query,len,&reply);
    if(sub_b){sub_add(SUB_owner_remote_ns,sub_now()-sub_b);sub_add(SUB_owner_remote_calls,1);}''',owner)
    # The wrapper is entered only when the ternary actually calls ReadIndex.
    edit(lookup,'''static int sub_owner_read(struct efs_raft_host *h, uint8_t group, int *hint)
{
    uint64_t sub_a=sub_session()?sub_now():0;
    int rc=host_read_index(h,group,hint);
    if(sub_a){sub_add(SUB_ri_ns,sub_now()-sub_a);sub_add(SUB_ri_calls,1);}
    return rc;
}

static int sub_touched(const uint8_t *map, uint32_t shard)
{
    if(sub_session())sub_add(SUB_bit_calls,1);
    return efs_session_bit_get(map,shard);
}

static int sub_result_read(struct efs_raft_host *h, uint8_t group, int *hint)
{
    sub_add(SUB_post_read_calls,1);
    return host_read_index(h,group,hint);
}

'''+lookup)
    for arg in ('rd32be(cmd + HOST_SESS_REG_LEN + 4 * i)','shard'):
        edit('efs_session_bit_get(rec.touched, '+arg+')','sub_touched(rec.touched, '+arg+')',lookup)
    edit('host_read_index(h, group, hint);','sub_owner_read(h, group, hint);',lookup)
    edit('    rc = efs_session_get(h->kv, uuid, &rec);','''    uint64_t sub_a=sub_session()?sub_now():0;
    rc = efs_session_get(h->kv, uuid, &rec);
    if(sub_a){sub_add(SUB_session_get_ns,sub_now()-sub_a);sub_add(SUB_session_get_calls,1);}''',lookup)
    edit('int proof=rc==EFS_OK && idx?EFS_OK:host_read_index(h,group,&hint);',
         'int proof=rc==EFS_OK && idx?EFS_OK:sub_result_read(h,group,&hint);',batch)
    edit('int proof=(settled || status_covered)?EFS_OK:host_read_index(h,group,&hint);',
         'int proof=(settled || status_covered)?EFS_OK:sub_result_read(h,group,&hint);',single)

    edit('    rc=host_ticket_batch_admit(h,tickets,shards,ns,&hint);','    SUB_MARK(session0);\n    rc=host_ticket_batch_admit(h,tickets,shards,ns,&hint);',batch)
    edit('    rc=host_propose_wait_idx(h,group,cmd,clen,&hint,&idx);',
         '''    sub_add(SUB_shards,ns);
    SUB_MARK(proposal0);
    rc=host_propose_wait_idx(h,group,cmd,clen,&hint,&idx);
    SUB_MARK(proof0);''',batch)
    edit('            int one=efs_session_accept(','''            uint64_t sub_a=sub_cur?sub_now():0;
            int one=efs_session_accept(''',batch)
    edit('            uint32_t state=0;', '''            if(sub_cur){sub_add(SUB_proof_session_ns,sub_now()-sub_a);sub_add(SUB_proof_session_calls,1);}
            uint32_t state=0;''',batch)
    edit('                one=efs_put_ticket_get(h->kv,&tickets[i],&state);', '''                if(sub_cur)sub_a=sub_now();
                one=efs_put_ticket_get(h->kv,&tickets[i],&state);
                if(sub_cur){sub_add(SUB_proof_ticket_ns,sub_now()-sub_a);sub_add(SUB_proof_ticket_calls,1);}''',batch)
    edit('    out->rc=rc;out->salt=', '    SUB_MARK(proof1);\n    out->rc=rc;out->salt=',batch)

    edit('        uint8_t ticket_read_covered=0;', '''        uint8_t ticket_read_covered=0;
        SUB_MARK(session0);''',single)
    edit('        if(cmd[0]!=EFS_MD_REQ_PUT_TICKET_STATUS)\n            rc=host_propose_wait_idx(h,group,cmd,clen,&hint,&idx);',
         '''        sub_add(SUB_shards,1);
        SUB_MARK(proposal0);
        if(cmd[0]!=EFS_MD_REQ_PUT_TICKET_STATUS)
            rc=host_propose_wait_idx(h,group,cmd,clen,&hint,&idx);
        SUB_MARK(proof0);''', single)
    edit('            if(proof==EFS_OK)proof=efs_session_accept(h->kv,shard,ticket->id.client_uuid,ticket->id.session_epoch);',
         '''            if(proof==EFS_OK) {
                uint64_t sub_a=sub_cur?sub_now():0;
                proof=efs_session_accept(h->kv,shard,ticket->id.client_uuid,ticket->id.session_epoch);
                if(sub_cur){sub_add(SUB_proof_session_ns,sub_now()-sub_a);sub_add(SUB_proof_session_calls,1);}
            }''', single)
    edit('            } else if(proof==EFS_OK)proof=efs_put_ticket_get(h->kv,ticket,&state);',
         '''            } else if(proof==EFS_OK) {
                uint64_t sub_a=sub_cur?sub_now():0;
                proof=efs_put_ticket_get(h->kv,ticket,&state);
                if(sub_cur){sub_add(SUB_proof_ticket_ns,sub_now()-sub_a);sub_add(SUB_proof_ticket_calls,1);}
            }''',single)
    edit('        out->rc=rc;out->salt=rc==EFS_OK?salt:0;out->index=idx;\n        out->leader_hint=hint;return;',
         '''        SUB_MARK(proof1);
        out->rc=rc;out->salt=rc==EFS_OK?salt:0;out->index=idx;
        out->leader_hint=hint;return;''',single)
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
