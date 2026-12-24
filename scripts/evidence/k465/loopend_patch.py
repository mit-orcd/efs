import sys
def sub(p, a, b, n):
    s = open(p).read(); 
    if b in s: return
    assert s.count(a) == n, (p, a, s.count(a)); open(p, 'w').write(s.replace(a, b))
sub('src/server/server_internal.h', '#define EFS_SERVER_MAX_CONNS 4096', '#define EFS_SERVER_MAX_CONNS 128', 1)
a = '        struct efs_msg_inode_reply *r = reply;\n'
sub('src/client/inode_rpc.c', a, a + '        { const char *mb = getenv("EFS_M_BUSY"); if (mb && !access(mb, F_OK)) r->status = EFS_INODE_RPC_BUSY; } /* measurement only */\n', 2)
