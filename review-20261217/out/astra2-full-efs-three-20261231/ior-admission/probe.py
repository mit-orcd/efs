"""Add per-ticket elapsed-time counters to a disposable client source tree."""
from pathlib import Path
assert not Path('.git').exists()
owner=Path('src/client/put_ticket_owner.c')
s=owner.read_text()
def change(old,new):
    global s
    assert s.count(old)==1,old
    s=s.replace(old,new)
change('#define ADMIT_GROUPS 4u', r'''/* Times are summed per ticket. Charge each participant the entire shared RPC. */
static uint64_t aq_now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return 1000000000ull * t.tv_sec + t.tv_nsec;
}
enum { AQ_COUNT, AQ_PICK, AQ_DISPATCH, AQ_BATCH_RPC, AQ_RETURN, AQ_SINGLE_RPC,
       AQ_BATCH_CALLS, AQ_BATCH_TICKETS, AQ_SINGLES, AQ_BATCH_ERRORS, AQ_FALLBACK,
       AQ_SENDER_NS, AQ_REJECTED, AQ_NR };
static uint64_t aq_total[4][AQ_NR];
static void aq_add(unsigned g, unsigned field, uint64_t x) {
    __atomic_fetch_add(&aq_total[g][field],x,__ATOMIC_RELAXED);
}
__attribute__((destructor)) static void aq_dump(void) {
    for(unsigned g=0;g<4;g++) {
        if (!__atomic_load_n(&aq_total[g][AQ_COUNT],__ATOMIC_RELAXED)) continue;
        fprintf(stderr,"ADMIT_SPLIT %u",g);
        for(unsigned i=0;i<AQ_NR;i++)
            fprintf(stderr," %llu",(unsigned long long)__atomic_load_n(&aq_total[g][i],__ATOMIC_RELAXED));
        fprintf(stderr,"\n");
    }
}
#define ADMIT_GROUPS 4u''')
change('struct admit_slot {','struct admit_slot {\n    uint64_t aq_pick, aq_sent, aq_end;')
change('struct admit_slot me = {NULL, t, 0, 0, 0};','struct admit_slot me = {.ticket=t};\n    uint64_t aq_enter=aq_now();')
change('        struct admit_slot *take[EFS_PUT_TICKET_BATCH_MAX];','''        uint64_t aq_pick=aq_now(), aq_sent=aq_pick, aq_end=aq_pick;
        struct admit_slot *take[EFS_PUT_TICKET_BATCH_MAX];''')
change('            rc = efs_client_rpc_put_ticket_batch(batch, n, 0, &mask);','''            aq_sent=aq_now();
            rc = efs_client_rpc_put_ticket_batch(batch, n, 0, &mask);
            aq_end=aq_now();
            aq_add(g,AQ_BATCH_CALLS,1);
            aq_add(g,AQ_BATCH_TICKETS,n);
            aq_add(g,AQ_SENDER_NS,aq_end-aq_sent);
            if(rc!=EFS_OK)aq_add(g,AQ_BATCH_ERRORS,1);''')
change('            take[i]->done = 1;', '''            take[i]->aq_pick=aq_pick;
            take[i]->aq_sent=aq_sent;
            take[i]->aq_end=aq_end;
            take[i]->done = 1;''')
change('    return ended != EFS_OK ? ended : me.admitted;', '''    uint64_t aq_left=aq_now();
    if(me.done){
        aq_add(g,AQ_COUNT,1);
        aq_add(g,AQ_PICK,me.aq_pick-aq_enter);
        aq_add(g,AQ_DISPATCH,me.aq_sent-me.aq_pick);
        aq_add(g,AQ_BATCH_RPC,me.aq_end-me.aq_sent);
        aq_add(g,AQ_RETURN,aq_left-me.aq_end);
        if(!me.admitted)aq_add(g,AQ_FALLBACK,1);
    } else aq_add(g,AQ_REJECTED,1);
    return ended != EFS_OK ? ended : me.admitted;''')
change('        rc = efs_client_rpc_put_ticket(out, 0, &state);','''        unsigned aq_g=efs_raft_shard_group(ticket_shard(out));
        uint64_t aq_before=aq_now();
        rc = efs_client_rpc_put_ticket(out, 0, &state);
        aq_add(aq_g,AQ_SINGLE_RPC,aq_now()-aq_before);
        aq_add(aq_g,AQ_SINGLES,1);''')
owner.write_text(s)
rpc=Path('src/client/inode_rpc.c')
s=rpc.read_text()
offset=s.index('static int rpc_put_ticket(')
prefix, s=s[:offset], s[offset:]
end=s.index('int efs_client_rpc_put_ticket(')
s,suffix=s[:end],s[end:]
s=r'''static uint64_t wire_totals[4][4];
static uint64_t wire_now(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;
}
__attribute__((destructor)) static void wire_dump(void) {
    for(unsigned g=0;g<4;g++) {
        if(!__atomic_load_n(&wire_totals[g][0],__ATOMIC_RELAXED))continue;
        fprintf(stderr,"ADMIT_WIRE %u",g);
        for(unsigned i=0;i<4;i++)fprintf(stderr," %llu",(unsigned long long)__atomic_load_n(&wire_totals[g][i],__ATOMIC_RELAXED));
        fprintf(stderr,"\n");
    }
}
'''+s
change('        efs_node_id_t nid=target;', '''        int aq_trace=probe_only==0 || probe_only==3;
        uint64_t aq_before=aq_trace?wire_now():0;
        efs_node_id_t nid=target;''')
change('        if(rpc_mkfs_exchange(nid,conn,body,len,&type,&payload,&bytes)) {','''        uint64_t aq_conn=aq_trace?wire_now():0;
        int aq_lost=rpc_mkfs_exchange(nid,conn,body,len,&type,&payload,&bytes);
        if(aq_trace){
            uint64_t aq_after=wire_now();
            uint64_t parts[]={1,n,(aq_conn-aq_before)*n,(aq_after-aq_conn)*n};
            for(unsigned i=0;i<4;i++)__atomic_fetch_add(&wire_totals[body[0]][i],parts[i],__ATOMIC_RELAXED);
        }
        if(aq_lost) {''')
rpc.write_text(prefix+s+suffix)
