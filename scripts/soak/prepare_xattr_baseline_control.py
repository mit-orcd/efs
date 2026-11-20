#!/usr/bin/env python3
"""Add only the lost-reply fault hook to a frozen-original source archive.

Run from the repair checkout: python3 scripts/soak/prepare_xattr_baseline_control.py
/absolute/baseline/archive. Build archive with EFS_FAULTS=1, then run its copied
live regression with EFS_XATTR_BASELINE_CONTROL=1. No production repair is copied.
"""
from pathlib import Path
import sys
root = Path(__file__).resolve().parents[2]
target = Path(sys.argv[1]).resolve()
p = target / 'src/client/inode_rpc.c'
s = p.read_text()
new = (root / 'src/client/inode_rpc.c').read_text()
a = new.index('/* Test-only one-shot loss')
b = new.index('/* Test-only: consume a committed CREATE', a)
hook = new[a:b].replace('EFS_OPID_WIRE_LEN', 'EFS_SESS_WIRE_LEN')
a = hook.index('        struct efs_opid_req q;')
b = hook.index('        dropped =', a)
hook = hook[:a] + '        fprintf(stderr,"test-xattr-reply-lost seq=legacy-session-only\\n");\n' + hook[b:]
assert 'rpc_fault_xattr_reply' not in s, 'already instrumented'
pos = s.index('#if EFS_FAULTS\n', s.index('static int rpc_writer_retry_pause(unsigned attempt);')) + len('#if EFS_FAULTS\n')
s = s[:pos] + hook + s[pos:]
anchor = 'if (!rc) rc=rpc_fault_create_reply(type,req,req_len,rtype,payload,plen);'
assert s.count(anchor) == 1
s = s.replace(anchor, 'if (!rc) rc=rpc_fault_xattr_reply(type,req,req_len,rtype,payload,plen);\n        ' + anchor)
p.write_text(s)
(target / 'tests/test_xattr_replay_live.py').write_text((root / 'tests/test_xattr_replay_live.py').read_text())
