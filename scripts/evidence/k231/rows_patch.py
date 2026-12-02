"""K231 measurement patch, not part of the build: python3 rows_patch.py <tree> adds to src/client/ops.c a line to the mount
log every 1000 rename_at and 1000 unlink calls, `k231-rows <inode_count of the table that holds the file>`, which
rename_rows.py and unlink_rows.py print. Apply to a copy of the tree, never to a commit."""
import sys
p=sys.argv[1]+'/src/client/ops.c'; s=open(p).read()
pr='''{ static unsigned long k231n; if (++k231n %% 1000 == 0) { struct efs_export *t = efs_export_table_for_ino(&g_client.export, %s); fprintf(stderr, "k231-rows %%llu\\n", t ? (unsigned long long)t->inode_count : 0ull); } }
'''
a=s.index("    if (victim)\n        efs_client_stage_evict_ino(victim);")
s=s[:a]+"    if (victim)\n        efs_client_stage_evict_ino(victim);\n    "+pr%'ino'+s[a+len("    if (victim)\n        efs_client_stage_evict_ino(victim);\n"):]
open(p,'w').write(s)

s=open(p).read()
pr2='{ static unsigned long k231u; if (++k231u %% 1000 == 0) { struct efs_export *t = efs_export_table_for_ino(&g_client.export, %s); fprintf(stderr, "k231-rows %%llu\\n", t ? (unsigned long long)t->inode_count : 0ull); } }\n'
a=s.index("int efs_client_link(")
b=s.rindex("    efs_client_stage_unpin(parent);\n    return EFS_OK;", 0, a)
s=s[:b]+"    if (victim_ino)\n    "+pr2%'victim_ino'+s[b:]
open(p,'w').write(s)
