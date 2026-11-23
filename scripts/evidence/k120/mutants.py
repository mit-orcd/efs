#!/usr/bin/env python3
"""K120 mutants of host_lock_wait: each must make tests/test_u4_wait_join.py fail (assertion, or a hang cut at 30 s).
Usage: python3 scripts/evidence/k120/mutants.py   (exit 0 when the clean source passes and every mutant is killed)"""
import os,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[3]
src=(root/'src/server/raft_host.c').read_text()
M={
 'no-join (second waiter per resend)':("    if (req->request.id.seq) {\n        for (w=h->wait_head;","    if (0 && req->request.id.seq) {\n        for (w=h->wait_head;"),
 'older joiner never released':[("while (!w->done && w->joins==my) {","while (!w->done) {"),("if (w->done || w->joins!=my) break;","if (w->done) break;")],
 'resend ignores the stored receipt':("        if(req->request.id.seq) {\n            struct efs_opid_reply receipt;\n            int known=","        if(0&&req->request.id.seq) {\n            struct efs_opid_reply receipt;\n            int known="),
}
def run(path):
    env=dict(os.environ);
    if path:env['EFS_U4_HOST_SOURCE']=str(path)
    try:return subprocess.run([sys.executable,str(root/'tests/test_u4_wait_join.py')],env=env,capture_output=True,timeout=30,cwd=root/'tests').returncode
    except subprocess.TimeoutExpired:return 'timeout'
bad=0
rc=run(None);print('clean:',rc);bad+=rc!=0
with tempfile.TemporaryDirectory(prefix='efs-k120-') as d:
    for name,edits in M.items():
        t=src
        for a,b in (edits if isinstance(edits,list) else [edits]):
            assert t.count(a)==1,name
            t=t.replace(a,b)
        p=Path(d)/'m.c';p.write_text(t);rc=run(p)
        print('mutant',name,'->',rc,'KILLED' if rc!=0 else 'SURVIVED');bad+=rc==0
sys.exit(1 if bad else 0)
