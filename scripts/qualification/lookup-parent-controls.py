#!/usr/bin/env python3
"""Compile real callback baseline and semantic regressions; each must assert-fail.

Run from any directory; optional first argument is the pre-candidate source ref.
Temporary sources/logs are removed. Requires cc, Python, and the Git baseline.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'tests'))
import csrc
baseline=sys.argv[1] if len(sys.argv)>1 else 'fc44a70969391b88fbba339bc316bf94fea297f7'
fuse=csrc.module('efs_fuse')
client=(root/'src/client/inode_rpc.c').read_text()
server=csrc.module('raft_host')
def changed(source,old,new):
    assert old in source, old
    return source.replace(old,new,1)
old_fuse='\n'.join(subprocess.check_output(['git','show',baseline+':'+p],cwd=root,text=True) for p in csrc.MODULES['efs_fuse'][1])
cases=[
 ('baseline-extra-parent-rpc','test_lookup_parent_authority.py','EFS_FUSE_SOURCE',old_fuse),
 ('permission-bypass','test_lookup_parent_authority.py','EFS_FUSE_SOURCE',changed(fuse,'rc = check_dir_x(&prow);','rc = check_dir_x(&prow); rc = 0;')),
 ('premature-victim-note','test_lookup_parent_authority.py','EFS_FUSE_SOURCE',changed(fuse,'if (!efs_mode_is_dir(prow.mode))','efs_client_lookup_note(&row);\n    if (!efs_mode_is_dir(prow.mode))')),
 ('wrong-parent-identity','test_lookup_parent_wire.py','EFS_INODE_RPC_SOURCE',changed(client,'if(r.parent_state!=EFS_LOOKUP_PARENT_PRESENT || r.parent.ino!=parent)','if(r.parent_state!=EFS_LOOKUP_PARENT_PRESENT)')),
 ('forward-proof-loss','test_lookup_parent_wire.py','EFS_RAFT_HOST_SOURCE',changed(server,'int have_parent = out->parent_state == EFS_LOOKUP_PARENT_PRESENT;','int have_parent = 0;')),
 ('retry-proof-loss','test_metadata_retry_budget.py','EFS_INODE_RPC_SOURCE',changed(client,'else if (lookup_parent.ino && lookup->parent_state','else if (0 && lookup_parent.ino && lookup->parent_state')),
]
with tempfile.TemporaryDirectory(prefix='efs-lookup-controls-') as directory:
    for label,test,variable,source in cases:
        path=Path(directory)/(label+'.c');path.write_text(source)
        env=dict(os.environ);env[variable]=str(path)
        run=subprocess.run([sys.executable,str(root/'tests'/test)],cwd=root,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=30)
        if run.returncode==0 or not ('Assertion' in run.stdout or 'assertion' in run.stdout) or 'error:' in run.stdout:
            raise SystemExit(f'{label}: did not reach intended assertion failure\n{run.stdout}')
        print(f'{label}: expected executable assertion failure PASS')
