"""hop_counters.py head|base: run in a private copy of the tree, never in a branch. Prints one line per forward a
member sends and, on a tree with the K583 bound (head), one per refused second forward; hop_cell.py counts them."""
import re, sys
p = 'src/server/raft_host.c'; s = open(p).read()
m = re.search(r'^static int host_inode_rpc_peer\([^{]*\{\n', s, re.M)
assert m
s = s[:m.end()] + '    fprintf(stderr, "k583-fwd type=%u peer=%d\\n", (unsigned)req_type, rid);\n' + s[m.end():]
if sys.argv[1] == 'head':
    old = '    return host_from_member && host_hosts(h, EFS_RAFT_GROUP_SHARD) && host_hosts(h, EFS_RAFT_GROUP_SHARD2);\n'
    assert s.count(old) == 1
    s = s.replace(old, '''    int yes = host_from_member && host_hosts(h, EFS_RAFT_GROUP_SHARD) && host_hosts(h, EFS_RAFT_GROUP_SHARD2);
    if (yes) fprintf(stderr, "k583-hop\\n");
    return yes;
''')
open(p, 'w').write(s)
