"""Add per-ticket elapsed-time counters to a disposable client source tree."""
from pathlib import Path
assert not Path('.git').exists()
def change(old,new):
    global s
    assert s.count(old)==1,old
    s=s.replace(old,new)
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
