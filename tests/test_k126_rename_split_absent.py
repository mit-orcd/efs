#!/usr/bin/env python3
"""K126: a rename onto an absent name in a SPLITTING directory adds no DEL of the absent local dentry.

The destination's local fallback is captured in a splitting directory even when nothing exists there
(its absent image is compared). It must join the transaction as a DEL part only when something is
there to delete: the logical destination exists or the captured local image is not absent. Otherwise the
absent local key gets only a version guard (K189). Source check of server_raft_host_rename_at; the mutant in scripts/evidence/k121/guard_mutants.py removes the clearing."""
import csrc

s = csrc.module('raft_host')
a = s.index('void server_raft_host_rename_at(')
rb = s[a:s.index('\n}\n', a)]
clear = ('    if (!xist && dloc_bytes == EFS_TXN_ABSENT) {\n        old_guard = dest_del_loc;\n'
         '        dest_del_loc = 0;\n    }\n')
assert rb.count(clear) == 1, 'the absent-and-absent case still adds a DEL part'
assert rb.index(clear) < rb.index('if (rc == EFS_OK && (dest_del_loc || old_guard))\n            rc = host_parts_add(&parts, dpsh);'), \
    'the clearing comes after the part is added'
assert rb.index('dest_del_loc = 1;') < rb.index(clear), 'the clearing comes before the capture sets the flag'
print('k126 rename absent destination in a splitting directory: no DEL part PASS')
