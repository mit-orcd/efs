#!/usr/bin/env python3
"""K397 diagnostic only, never for merge. Usage: exchanges.py TREE   (after timed.py)

Adds `k397t` stamps after each step before the admission, `k397x` for every raft command exchange (member, group,
command, transport and reply result, ms) and `k397a` for every reply wait over 1 s (member, ms, caller)."""
import pathlib, sys

tree = pathlib.Path(sys.argv[1])

def patch(rel, old, new):
    p = tree / rel
    s = p.read_text()
    assert s.count(old) == 1, (rel, old)
    p.write_text(s.replace(old, new))

SAY = 'fprintf(stderr,"k397t tid=%lu {}\\n",(unsigned long)pthread_self(){});'
patch('src/client/put_ticket_owner.c', '    int rc = file_generation(ino, &gen);\n    if (rc != EFS_OK) return rc;\n',
      '    int rc = file_generation(ino, &gen);\n    ' + SAY.format('admit-generation rc=%d', ',rc') + '\n'
      '    if (rc != EFS_OK) return rc;\n')
patch('src/client/put_ticket_owner.c',
      'delta_len, order, out);\n    if (rc != EFS_OK) return rc;\n    /* From here',
      'delta_len, order, out);\n    ' + SAY.format('admit-ledger rc=%d', ',rc') + '\n    if (rc != EFS_OK) return rc;\n    /* From here')
patch('src/client/inode_rpc.c',
      '    if(!conn || efs_conn_send_msg(conn,EFS_MSG_RAFT_MKFS,body,len))return -1;\n'
      '    efs_client_conn_await_reply(nid,conn);\n'
      '    return efs_conn_recv_msg(conn,type,payload,bytes);\n',
      '    if(!conn){fprintf(stderr,"k397x tid=%lu nid=%u grp=%u cmd=%u noconn\\n",(unsigned long)pthread_self(),(unsigned)nid,body[0],body[1]);return -1;}\n'
      '    struct timespec a,b;clock_gettime(CLOCK_MONOTONIC,&a);\n'
      '    int x=efs_conn_send_msg(conn,EFS_MSG_RAFT_MKFS,body,len)?-1:0;\n'
      '    if(!x){efs_client_conn_await_reply(nid,conn);x=efs_conn_recv_msg(conn,type,payload,bytes);}\n'
      '    clock_gettime(CLOCK_MONOTONIC,&b);\n'
      '    int rrc=999;if(!x && *type==EFS_MSG_RAFT_MKFS_REPLY && *bytes==sizeof(struct efs_msg_raft_mkfs_reply)){struct efs_msg_raft_mkfs_reply r;memcpy(&r,*payload,sizeof(r));rrc=r.rc;}\n'
      '    static unsigned told;if(__atomic_fetch_add(&told,1,__ATOMIC_RELAXED)<20000)\n'
      '        fprintf(stderr,"k397x tid=%lu nid=%u grp=%u cmd=%u xrc=%d rc=%d ms=%lld\\n",(unsigned long)pthread_self(),(unsigned)nid,body[0],body[1],x,rrc,\n'
      '            (long long)(b.tv_sec-a.tv_sec)*1000+(b.tv_nsec-a.tv_nsec)/1000000);\n'
      '    return x;\n')
p = tree / 'src/client/node_cache.c'
s = p.read_text()
head = 'void efs_client_conn_await_reply(efs_node_id_t node_id, struct efs_conn *conn)\n{\n'
assert s.count(head) == 1
i = s.index(head)
j = s.index('\n}\n', i) + 3
wrap = (head + '    struct timespec a,b;clock_gettime(CLOCK_MONOTONIC,&a);\n    k397_await(node_id,conn);\n'
        '    clock_gettime(CLOCK_MONOTONIC,&b);\n'
        '    long long ms=(long long)(b.tv_sec-a.tv_sec)*1000+(b.tv_nsec-a.tv_nsec)/1000000;\n'
        '    if(ms>1000)fprintf(stderr,"k397a tid=%lu nid=%u ms=%lld caller=%+ld\\n",(unsigned long)pthread_self(),(unsigned)node_id,ms,\n'
        '        (long)((const char*)__builtin_return_address(0)-(const char*)efs_client_conn_await_reply));\n}\n')
s = s[:i] + head.replace('void efs_client_conn_await_reply(', 'static void k397_await(') + s[i + len(head):j] + wrap + s[j:]
p.write_text(s)
