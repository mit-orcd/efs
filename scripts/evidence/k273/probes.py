#!/usr/bin/env python3
"""K273 probes: run in a scratch copy of devel db6876768, never commit the result. Edits the three size-claim checks of
the metadata leader to print what they refuse, and the client to print its claims and staged appends. Then
`make EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd` and run scripts/evidence/k272/refused_report.py with
EFS_RAFT_DBG=1, keeping its cluster directory (the logs name the refusing check per inode).
"""
def sub(f, old, new, n=1):
    s = open(f).read()
    assert s.count(old) >= 1, (f, old)
    open(f, 'w').write(s.replace(old, new, n))
P = 'fprintf(stderr, "K273 %s ino=%%llu claim=%%llu bound=%%llu\\n", (unsigned long long)(%s), (unsigned long long)(%s), (unsigned long long)(%s))'
def busy(site, ino, claim, bound): return 'return (' + P % (site, ino, claim, bound) + ', EFS_ERR_BUSY);'
f = 'src/meta/meta_apply/publish.c'
sub(f, 'if (cur.nopen && p->new_size > cur.watermark)\n                return EFS_ERR_BUSY;',
    'if (cur.nopen && p->new_size > cur.watermark)\n                ' + busy('pub-watermark', 'p->ino', 'p->new_size', 'cur.watermark'))
sub(f, 'if (ln.append_bar && p->new_size > ln.append_bar)\n        return EFS_ERR_BUSY;',
    'if (ln.append_bar && p->new_size > ln.append_bar)\n        ' + busy('pub-bar', 'p->ino', 'p->new_size', 'ln.append_bar'))
f = 'src/meta/meta_apply/pub_stage.c'
sub(f, 'if (open && dec != EFS_TXN_COMMIT)\n            return EFS_ERR_BUSY;',
    'if (open && dec != EFS_TXN_COMMIT)\n            ' + busy('pin-watermark', 'ino', 'rd64(pay + 17)', 'cur.watermark'))
f = 'src/client/write.c'
sub(f, '        irecs[out].owed_epoch = epoch;\n        out++;',
    '        irecs[out].owed_epoch = epoch;\n        fprintf(stderr, "K273 claim ino=%llu size=%llu owed=%llu nchunk=%u\\n", (unsigned long long)irecs[k].ino, (unsigned long long)size, (unsigned long long)owed, *pcn);\n        out++;')
sub(f, 'void efs_client_append_stage_commit(struct efs_append_stage *p, uint64_t offset, const void *bytes)\n{',
    'void efs_client_append_stage_commit(struct efs_append_stage *p, uint64_t offset, const void *bytes)\n{\n    if (p) fprintf(stderr, "K273 reserved ino=%llu off=%llu len=%zu\\n", (unsigned long long)p->ino, (unsigned long long)offset, p->size);')
print('instrumented')
