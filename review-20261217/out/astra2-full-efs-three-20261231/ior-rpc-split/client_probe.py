"""After wire.py, time client admission exchanges in a disposable source tree.

EFS_T1_CLIENT_TRACE names a new, private TSV file. Data is written only at
client exit. Each RPC attempt has one record. Keep lost/retried calls visible
so the analyzer can reject ambiguous joins. Times are local monotonic ns.
"""
from pathlib import Path


def add_client_probe():
    if Path('.git').exists():
        raise SystemExit('Use an unpacked disposable source tree')
    path = Path('src/client/inode_rpc.c')
    text = path.read_text()
    if 'struct t1_client_stamp' in text:
        raise SystemExit('Client trace already applied')

    def edit(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise ValueError('Check the source and wire.py probe before adding ' + old[:60])
        text = text.replace(old, new)

    signature = '''static int rpc_mkfs_exchange(efs_node_id_t nid,struct efs_conn *conn,const uint8_t *body,uint32_t len,
                             uint8_t *type,void **payload,uint32_t *bytes)'''
    start = text.index(signature)
    end = text.index('\n}', start) + 2
    original = text[start:end]
    traced = original.replace('rpc_mkfs_exchange(', 't1_mkfs_exchange(', 1).replace(
        'uint32_t *bytes)', 'uint32_t *bytes,struct t1_client_stamp *stamp)', 1)
    before = '''    if(!conn || efs_conn_send_msg(conn,EFS_MSG_RAFT_MKFS,body,len))return -1;
    efs_client_conn_await_reply(nid,conn);
    int lost=efs_conn_recv_msg(conn,type,payload,bytes);'''
    if traced.count(before) != 1:
        raise ValueError('Check exchange boundaries')
    traced = traced.replace(before, '''    if(!conn)return -1;
    if(stamp)stamp->start=wire_now();
    int send_rc=efs_conn_send_msg(conn,EFS_MSG_RAFT_MKFS,body,len);
    if(stamp)stamp->sent=wire_now();
    if(send_rc)return -1;
    efs_client_conn_await_reply(nid,conn);
    if(stamp)stamp->armed=wire_now();
    int lost=efs_conn_recv_msg(conn,type,payload,bytes);
    if(stamp)stamp->end=wire_now();''')
    recorder = r'''static uint64_t wire_now(void);
struct t1_client_stamp {
    uint64_t start,sent,armed,end;
};
struct t1_client_row {
    struct efs_opid first;
    uint32_t count,group,attempt,nid;
    int lost;
    uint64_t conn,exchange,send,await,recv;
    int ready;
};
/* One IOR mount can admit at most 65,536 singles without repeat work.
 * Reserve some extra capacity. Each writer owns a separate row. */
#define T1_CLIENT_CAP 70000u
static struct t1_client_row t1_rows[T1_CLIENT_CAP];
static unsigned t1_next;
static int t1_enabled;

__attribute__((constructor)) static void t1_client_init(void)
{
    const char *p=getenv("EFS_T1_CLIENT_TRACE");
    t1_enabled=p && *p;
}
static void t1_client_note(const struct efs_put_ticket *ticket,unsigned count,
                           unsigned group,unsigned attempt,unsigned nid,int lost,
                           uint64_t conn,uint64_t exchange,const struct t1_client_stamp *t)
{
    unsigned i=__atomic_fetch_add(&t1_next,1,__ATOMIC_RELAXED);
    if(i>=T1_CLIENT_CAP)return;
    struct t1_client_row *r=&t1_rows[i];
    r->first=ticket->id;
    r->count=count;
    r->group=group;
    r->attempt=attempt;
    r->nid=nid;
    r->lost=lost;
    r->conn=conn;
    r->exchange=exchange;
    r->send=t->sent ? t->sent-t->start : 0;
    r->await=t->armed ? t->armed-t->sent : 0;
    r->recv=t->end ? t->end-t->armed : 0;
    __atomic_store_n(&r->ready,1,__ATOMIC_RELEASE);
}
__attribute__((destructor)) static void t1_client_dump(void)
{
    if(!t1_enabled)return;
    const char *p=getenv("EFS_T1_CLIENT_TRACE");
    if(!p || !*p)return;
    FILE *f=fopen(p,"wx");
    if(!f){perror("EFS_T1_CLIENT_TRACE");return;}
    fprintf(f,"uuid\tepoch\tseq\tn\tgroup\tattempt\tnid\tlost\tconn_ns\texchange_ns\tsend_ns\tawait_ns\trecv_ns\n");
    unsigned count=__atomic_load_n(&t1_next,__ATOMIC_ACQUIRE);
    if(count>T1_CLIENT_CAP)fprintf(f,"OVERFLOW\n");
    for(unsigned i=0;i<count && i<T1_CLIENT_CAP;i++){
        struct t1_client_row *r=&t1_rows[i];
        if(!__atomic_load_n(&r->ready,__ATOMIC_ACQUIRE)){
            fprintf(f,"UNFINISHED\n");
            continue;
        }
        char uuid[2*EFS_OPID_UUID_LEN+1];
        static const char hex[]="0123456789abcdef";
        for(unsigned j=0;j<EFS_OPID_UUID_LEN;j++){
            unsigned byte=r->first.client_uuid[j];
            uuid[2*j]=hex[byte>>4];
            uuid[2*j+1]=hex[byte&15];
        }
        uuid[2*EFS_OPID_UUID_LEN]=0;
        fprintf(f,"%s\t%u\t%llu\t%u\t%u\t%u\t%u\t%d\t%llu\t%llu\t%llu\t%llu\t%llu\n",
            uuid,(unsigned)r->first.session_epoch,(unsigned long long)r->first.seq,
            r->count,r->group,r->attempt,r->nid,r->lost,
            (unsigned long long)r->conn,(unsigned long long)r->exchange,
            (unsigned long long)r->send,(unsigned long long)r->await,(unsigned long long)r->recv);
    }
    if(fclose(f))perror("EFS_T1_CLIENT_TRACE");
}

'''
    wrapper = signature + '''
{
    return t1_mkfs_exchange(nid,conn,body,len,type,payload,bytes,NULL);
}'''
    edit(original, recorder + traced + '\n\n' + wrapper)
    edit('        uint64_t aq_conn=aq_trace?wire_now():0;\n'
         '        int aq_lost=rpc_mkfs_exchange(nid,conn,body,len,&type,&payload,&bytes);',
         '''        struct t1_client_stamp t1_stamp={0};
        int t1_trace=aq_trace && t1_enabled;
        uint64_t aq_conn=aq_trace?wire_now():0;
        int aq_lost=t1_mkfs_exchange(nid,conn,body,len,&type,&payload,&bytes,
                                     t1_trace?&t1_stamp:NULL);''')
    edit('            uint64_t aq_after=wire_now();', '''            uint64_t aq_after=wire_now();
            if(t1_trace)t1_client_note(ticket,n,body[0],attempt,nid,aq_lost,
                                       aq_conn-aq_before,aq_after-aq_conn,&t1_stamp);''')
    path.write_text(text)


add_client_probe()
