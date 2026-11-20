#!/usr/bin/env python3
"""K114 U4 finish: mutants of rpc_reply_wait_cut. Usage: cut_mutants.py BUILD_TREE
Applies one text mutation at a time to BUILD_TREE/src/client/inode_rpc.c, runs
`python3 tests/test_node_waiter_cut.py gating` there and restores the file. A mutant is killed only when the
run fails (the label says assert, compile or other: a compile error is not a kill). Exit 1 if any survives."""
import subprocess, sys
T=sys.argv[1]
f=T+'/src/client/inode_rpc.c'
orig=open(f).read()
M=[
("setattr: chmod/chown/utimens not cut (truncate only)","return (own != 0) != (times != 0);","return 0;"),
("setattr: mixed own+times allowed","return (own != 0) != (times != 0);","return own != 0 || times != 0;"),
("setattr: unknown mask bit allowed","if (mask & ~(own | times | EFS_SETATTR_SIZE))\n            return 0;","if (0)\n            return 0;"),
("setattr: size with ATIME allowed","return !own && !(mask & EFS_SETATTR_ATIME);","return !own;"),
("setattr: size with chmod allowed","return !own && !(mask & EFS_SETATTR_ATIME);","return !(mask & EFS_SETATTR_ATIME);"),
("setattr: op-id length not required","req_len != sizeof(struct efs_msg_inode_setattr) + EFS_OPID_WIRE_LEN)\n            return 0;","req_len < sizeof(struct efs_msg_inode_setattr))\n            return 0;"),
("hold not cut","return req_len == sizeof(struct efs_msg_inode_hold) + EFS_OPID_WIRE_LEN;","return 0;"),
("hold any length","return req_len == sizeof(struct efs_msg_inode_hold) + EFS_OPID_WIRE_LEN;","return req_len >= sizeof(struct efs_msg_inode_hold);"),
("flock: WAIT/RETAINED not excluded","!(op & (EFS_FLOCK_WAIT | EFS_FLOCK_RETAINED)) &&","1 &&"),
("flock: RETAINED not excluded","(EFS_FLOCK_WAIT | EFS_FLOCK_RETAINED)","(EFS_FLOCK_WAIT)"),
("flock: blocking allowed","(op & (EFS_FLOCK_NB | EFS_FLOCK_UN)) &&","1 &&"),
("flock: length not checked","req_len == sizeof(struct efs_msg_inode_flock) + EFS_FLOCK_RANGE_LEN + EFS_OPID_WIRE_LEN;\n    }","1;\n    }"),
("flock not cut","if (!req || req_len < sizeof(struct efs_msg_inode_flock))\n            return 0;","return 0;"),
("xattr not cut","return x && req_len >= sizeof(*x) && (x->op == EFS_XATTR_SET || x->op == EFS_XATTR_REMOVE) &&","return 0 &&"),
("xattr remove not cut","(x->op == EFS_XATTR_SET || x->op == EFS_XATTR_REMOVE)","(x->op == EFS_XATTR_SET)"),
("xattr set not cut","(x->op == EFS_XATTR_SET || x->op == EFS_XATTR_REMOVE)","(x->op == EFS_XATTR_REMOVE)"),
("xattr length not checked","req_len == sizeof(*x) + (uint32_t)x->nlen + x->vlen + EFS_OPID_WIRE_LEN;","1;"),
("xattr name length ignored","(uint32_t)x->nlen + x->vlen","x->vlen"),
]
res=[]
try:
  for name,a,b in M:
    assert orig.count(a)>=1,name
    open(f,'w').write(orig.replace(a,b,1))
    r=subprocess.run(['python3','tests/test_node_waiter_cut.py','gating'],cwd=T,capture_output=True,text=True)
    why='compile' if 'error:' in r.stderr else 'assert' if ('Assertion' in r.stderr or 'cut=' in r.stderr) else 'other'
    res.append((name,r.returncode and why=='assert'))
    print('KILLED' if r.returncode else 'SURVIVED',why,name,flush=True)
finally:
  open(f,'w').write(orig)
sys.exit(0 if all(k for _,k in res) else 1)
