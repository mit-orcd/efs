import sys
p, flag = sys.argv[1:]
s = open(p).read()
for a, add in (
    ('    if (prepared == EFS_OK) prepared = sent;\n    ctx->nrefs = ctx->images = 0;\n',
     '    if (decision == EFS_TXN_COMMIT && !access("%s", F_OK)) { fprintf(stderr, "k410-forced-refusal\\n"); prepared = EFS_ERR_STALE; }\n'),
    ('    memset(&sa, 0, sizeof(sa));\n    sa.mask = mask & (EFS_META_SET_MODE | EFS_META_SET_UID | EFS_META_SET_GID);\n',
     '    if (!access("%s", F_OK)) { fprintf(stderr, "k410-forced-refusal\\n"); set_inode_rc(out, EFS_ERR_BUSY, -1); return; }\n')):
    assert s.count(a) == 1, a
    s = s.replace(a, add % flag + a if a.startswith('    memset') else a + add % flag)
open(p, 'w').write(s)
