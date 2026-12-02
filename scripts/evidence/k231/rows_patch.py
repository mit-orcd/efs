"""K231 measurement patch, not part of the build: python3 rows_patch.py <tree> adds to src/client/ops.c a line to the mount
log every 1000 rename_at and 1000 unlink calls, `k231-rows <inode_count of the table that holds the file>`, which
rename_rows.py and unlink_rows.py print. Apply to a copy of the tree, never to a commit."""
import sys
p=sys.argv[1]+'/src/client/ops.c'; s=open(p).read()
pr='''{ static unsigned long k231n; if (++k231n %% 1000 == 0) { struct efs_export *t = efs_export_table_for_ino(&g_client.export, %s); fprintf(stderr, "k231-rows %%llu bytes %%llu\\n", t ? (unsigned long long)t->inode_count : 0ull, (unsigned long long)efs_export_staged_bytes(&g_client.export)); } }
'''
a=s.index("    if (victim)\n        efs_client_stage_evict_ino(victim);")
s=s[:a]+"    if (victim)\n        efs_client_stage_evict_ino(victim);\n    "+pr%'ino'+s[a+len("    if (victim)\n        efs_client_stage_evict_ino(victim);\n"):]
open(p,'w').write(s)

s=open(p).read()
pr2='{ static unsigned long k231u; if (++k231u %% 1000 == 0) { struct efs_export *t = efs_export_table_for_ino(&g_client.export, %s); fprintf(stderr, "k231-rows %%llu bytes %%llu\\n", t ? (unsigned long long)t->inode_count : 0ull, (unsigned long long)efs_export_staged_bytes(&g_client.export)); } }\n'
a=s.index("int efs_client_link(")
b=s.rindex("    efs_client_stage_unpin(parent);\n    return EFS_OK;", 0, a)
s=s[:b]+"    if (victim_ino)\n    "+pr2%'victim_ino'+s[b:]
open(p,'w').write(s)

if len(sys.argv) > 2 and sys.argv[2] == 'vic':
    # the first 12 rename_at calls: does the local lookup find the destination name, and which inode does the request name
    s = open(p).read()
    key = "    if (efs_export_rename_at(&g_client.export, old_parent, old_name,\n"
    a = s.index(key)
    probe = ('    { static unsigned k231v; if (k231v++ < 12) fprintf(stderr, "k231-vic n=%u local=%llu named=%llu src=%llu have_vic=%d\\n", k231v, '
             '(unsigned long long)victim, (unsigned long long)vic.ino, (unsigned long long)ino, have_vic); }\n')
    open(p, 'w').write(s[:a] + probe + s[a:])
    # where the destination name stops resolving: after the local rename, after the evict, after the parent refresh
    s = open(p).read()
    def look(tag):
        lk = tag != 'after-local-rename'  # idx_mu is already held there
        return ('    { static unsigned k231w; struct efs_inode k231i; ' + ('pthread_mutex_lock(&g_client.idx_mu); ' if lk else '') + 'int k231r = efs_export_lookup(&g_client.export, new_parent, new_name, &k231i); '
                + ('pthread_mutex_unlock(&g_client.idx_mu); ' if lk else '') + 'if (k231w++ < 12) fprintf(stderr, "k231-at %s n=%%u rc=%%d ino=%%llu\\n", k231w, k231r, (unsigned long long)(k231r ? 0 : k231i.ino)); }\n' % tag)
    for key, tag in (("    struct efs_victim vic;\n    int have_vic = 0, fresh_vic = 0;\n", 'before-victim'),
                     ("    efs_client_lock_dirs2(ino, new_parent);\n    pthread_mutex_lock(&g_client.idx_mu);\n    /* K231: a renamed-over", 'after-rpc'),
                     ("    efs_client_stage_touch(ino);\n    /* No dirty mark", 'after-local-rename'),
                     ("    /* Both parent times changed on the server.", 'after-evict'),
                     ("    efs_client_stage_unpin(new_parent);\n    efs_client_stage_unpin(old_parent);\n    efs_client_stage_unpin(ino);\n    return EFS_OK;\n}\n\nstatic int first_child_name_cb", 'at-return')):
        a = s.index(key)
        s = s[:a] + look(tag) + s[a:]
    open(p, 'w').write(s)

if len(sys.argv) > 2 and sys.argv[2] == 'vic':
    # who rebinds a row's name back: the first 6 rebinds of a row named v in efs_export_upsert_inode, with a backtrace
    p2 = sys.argv[1] + '/src/meta/metadata.c'
    m = open(p2).read()
    key = "        /* Rebind the existing row (rename between base fetch and rebase):\n"
    a = m.index(key)
    probe = ('        { static unsigned k231b; if (inamep(ex, cur)[0] == 0x76 && !inamep(ex, cur)[1] && k231b++ < 6) { void *k231bt[12]; fprintf(stderr, "k231-rebind ino=%llu from=%llu/%s to=%llu/%s\\n", '
             '(unsigned long long)rec->ino, (unsigned long long)cur->parent, inamep(ex, cur), (unsigned long long)rec->parent, rec->name); '
             'backtrace_symbols_fd(k231bt, backtrace(k231bt, 12), 2); } }\n')
    m = '#include <execinfo.h>\n' + m[:a] + probe + m[a:]
    open(p2, 'w').write(m)

if len(sys.argv) > 2 and sys.argv[2] == 'lk':
    # member lookups: every 1000th call of each lookup RPC prints `k231-lookups <function> <calls so far>`
    p3 = sys.argv[1] + '/src/client/inode_rpc.c'
    t = open(p3).read()
    for fn in ('efs_client_rpc_lookup_path', 'efs_client_rpc_lookup_parent', 'efs_client_rpc_lookup'):
        a = t.index('\nint %s(' % fn)
        b = t.index('{\n', a) + 2
        t = t[:b] + ('    { static unsigned long k231l; if (++k231l %% 1000 == 0) fprintf(stderr, "k231-lookups %s %%lu\\n", k231l); }\n' % fn) + t[b:]
    open(p3, 'w').write(t)
