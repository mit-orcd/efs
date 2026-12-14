#!/usr/bin/env python3
"""K372 diagnostic only, never for merge. Usage: when.py TREE

Makes the client say what became of a CREATE after open() failed: `k372 queued` when the call is handed to the retry
worker, `k372 done by=probe` when a receipt shows the member already had applied it, `k372 done by=submit` when the
client's own re-send got the receipt (the file was created, or confirmed, by that send)."""
import pathlib, sys

tree = pathlib.Path(sys.argv[1])

def patch(rel, old, new):
    p = tree / rel
    s = p.read_text()
    assert s.count(old) == 1, (rel, old)
    p.write_text(s.replace(old, new))

SAY = ('if(r->complete)fprintf(stderr,"k372 done by=%s seq=%llu name=%s result=%d\\n",WHO,'
       '(unsigned long long)r->wire.q.id.seq,r->wire.create.name,r->result);')
patch('src/client/inode_rpc.c', '    int rc=create_request_rpc(r,1);\n',
      '    int rc=create_request_rpc(r,1);\n    ' + SAY.replace('WHO', '"probe"') + '\n')
patch('src/client/inode_rpc.c', '    return create_request_revocation(r,create_request_rpc(r,0));\n',
      '    int z=create_request_revocation(r,create_request_rpc(r,0));\n    ' + SAY.replace('WHO', '"submit"') + '\n    return z;\n')
patch('src/client/efs_fuse/open.c', '    entry->next=NULL;\n    pthread_mutex_lock(&g_pending_create_mu);\n',
      '    entry->next=NULL;\n    static unsigned told;\n    if(__atomic_fetch_add(&told,1,__ATOMIC_RELAXED)<200)\n'
      '        fprintf(stderr,"k372 queued seq=%llu name=%s\\n",(unsigned long long)entry->request.wire.q.id.seq,'
      'entry->request.wire.create.name);\n    pthread_mutex_lock(&g_pending_create_mu);\n')
