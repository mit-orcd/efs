"""Sample Linux TCP_INFO outside both ends of the client transfer envelope.
For the paired control and candidate only, on unpacked instrumented source.
"""
from pathlib import Path

def add_tcp_info():
    path = Path('src/client/inode_rpc.c')
    if Path('.git').exists():
        raise SystemExit('Use disposable source')
    source = path.read_text()

    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(old[:80])
        source = source.replace(old, new)

    replace('struct t1_client_stamp {', '''#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
static int t1_tcp_snapshot(int fd, uint32_t *total, uint32_t *rto)
{
    struct tcp_info info={0};
    socklen_t n=sizeof(info);
    if(getsockopt(fd,IPPROTO_TCP,TCP_INFO,&info,&n) ||
       n<offsetof(struct tcp_info,tcpi_total_retrans)+sizeof(info.tcpi_total_retrans))
        return 0;
    *total=info.tcpi_total_retrans;
    if(rto)*rto=info.tcpi_rto;
    return 1;
}
struct t1_client_stamp {
    uint32_t tcp_valid,tcp_before,tcp_after,tcp_rto;''')
    replace('    int ready;\n};\n/* One IOR','    uint32_t tcp_valid,tcp_before,tcp_after,tcp_rto;\n    int ready;\n};\n/* One IOR')
    replace('    r->lost=lost;', '''    r->lost=lost;
    r->tcp_valid=t->tcp_valid;
    r->tcp_before=t->tcp_before;
    r->tcp_after=t->tcp_after;
    r->tcp_rto=t->tcp_rto;''')
    replace('    if(stamp)stamp->start=wire_now();', '''    if(stamp && conn->kind==EFS_CONN_TCP)
        stamp->tcp_valid=t1_tcp_snapshot(conn->fd,&stamp->tcp_before,&stamp->tcp_rto);
    if(stamp)stamp->start=wire_now();''')
    replace('    if(stamp)stamp->end=wire_now();', '''    if(stamp)stamp->end=wire_now();
    if(stamp && stamp->tcp_valid)
        stamp->tcp_valid=t1_tcp_snapshot(conn->fd,&stamp->tcp_after,NULL);''')
    replace(r'await_ns\trecv_ns\n");',r'await_ns\trecv_ns\ttcp_valid\ttcp_before\ttcp_after\ttcp_rto\n");')
    replace(r'\t%llu\n",'+'\n            uuid,', r'\t%llu\t%u\t%u\t%u\t%u\n",'+'\n            uuid,')
    replace('(unsigned long long)r->recv);','''(unsigned long long)r->recv,
            r->tcp_valid,r->tcp_before,r->tcp_after,r->tcp_rto);''')
    path.write_text(source)

add_tcp_info()
