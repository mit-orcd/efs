#!/usr/bin/env python3
"""Controls that fail on devel: run this branch's tests inside a clean copy of
devel's source. Each must exit nonzero at its own assertion, never at compile.
Usage: python3 scripts/evidence/u2/controls_unit.py <devel-ref>   (run in the worktree)
Cases: close cleanup (HOLD's direct close tags still applied on devel) and own-group
lookup (absent parent guessed as hashed placement). B1 and the lane markers exist
only in this branch's own fix: their controls are the mutants. Prints one line per case; exit 0 only if every control failed
with its expected assertion text.
"""
import subprocess,sys,tempfile,shutil
from pathlib import Path
root=Path(__file__).resolve().parents[3];ref=sys.argv[1]
cases=[('tests/test_close_effects.py',[],'host_tag_bad(0,retired,2)'),
       ('tests/test_k136_own_group.py',['--case','lookup'],'absent parent is not hashed placement')]
bad=0
with tempfile.TemporaryDirectory(prefix='efs-u2-control-') as d:
    tar=subprocess.run(['git','archive',ref],cwd=root,capture_output=True,check=True).stdout
    subprocess.run(['tar','-x','-C',d],input=tar,check=True)
    for test,extra,expect in cases:
        shutil.copy(root/test,Path(d)/test)
        r=subprocess.run([sys.executable,test]+extra,cwd=d,capture_output=True,text=True)
        ok=r.returncode!=0 and expect in r.stderr+r.stdout
        print(('FAILS ON DEVEL (ok)' if ok else 'UNEXPECTED'),test,'exit',r.returncode)
        if not ok:bad=1;print((r.stderr+r.stdout)[-600:])
sys.exit(bad)
