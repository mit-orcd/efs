#!/usr/bin/env python3
"""K379: each one-line mutation of the truncate sweep must turn tests/test_k379_trunc_unhosted.py red.
Run from the tree root: python3 scripts/evidence/k379/mutations.py"""
import os, subprocess, sys, tempfile
sys.path.insert(0,'tests'); import csrc
s=csrc.module('raft_host','EFS_TRUNC_GC_SOURCE')
guard='unsigned down = 0; /* groups whose stamps could not be read in this pass */\n\n    memset(&c, 0, sizeof(c));\n'
muts={
 'the defect: return without both groups':(guard,guard+'    if (!host_hosts(h, EFS_RAFT_GROUP_SHARD) || !host_hosts(h, EFS_RAFT_GROUP_SHARD2)) return result;\n'),
 'failure counted as swept':('        *down |= bit;\n    }\n','        *down |= bit;\n    }\n    st[0] = lanes, st[1] = st[2] = 0; return 1;\n'),
 'held ignored':('stale |= st[1] != 0;','(void)stale;'),
 'no import recheck':('if (host_trunc_stamps_unready(h, group, &after) || after != before)','if (0 && (host_trunc_stamps_unready(h, group, &after) || after != before))'),
 'group not remembered down':('        *down |= bit;\n','        (void)bit;\n'),
 'no import/resync check':('static int host_trunc_stamps_unready(struct efs_raft_host *h, uint8_t group, uint64_t *import_gen)\n{\n',
                           'static int host_trunc_stamps_unready(struct efs_raft_host *h, uint8_t group, uint64_t *import_gen)\n{\n    return 0;\n'),
 'no lane-group check':('            bad = 1;\n    if (bad) {\n        out->rc = EFS_ERR_INVAL;','            (void)0;\n    if (bad) {\n        out->rc = EFS_ERR_INVAL;'),
 'no remote cursor':('                if (st[2] > moved[g] || (st[0] && st[0] != asked))\n','                if (0)\n'),
}
green=0
with tempfile.TemporaryDirectory(prefix='efs-k379-mut-') as tmp:
    p=os.path.join(tmp,'mut.c')
    for name,(a,b) in muts.items():
        assert s.count(a)==1,(name,s.count(a))
        open(p,'w').write(s.replace(a,b))
        r=subprocess.run([sys.executable,'tests/test_k379_trunc_unhosted.py'],env=dict(os.environ,EFS_TRUNC_GC_SOURCE=p),capture_output=True,text=True)
        lines=[l for l in r.stderr.splitlines() if 'K379:' in l or 'Assertion' in l or ': error:' in l]
        print(f'{name}: rc={r.returncode} | {lines[0][-160:] if lines else r.stderr[-200:]}')
        green+=r.returncode==0 or bool(lines and ': error:' in lines[0])
sys.exit(1 if green else 0)
