#!/usr/bin/env python3
"""E2 baseline and synchronization-mutant kill check; raw output stays local."""
from pathlib import Path
import subprocess
import tempfile
root = Path(__file__).resolve().parents[3]
base = subprocess.check_output(['git','show','199f48cd0b28ff02355fcb9e4519aca3c6ee5676:src/client/write.c'],cwd=root,text=True)
source = (root/'src/client/write.c').read_text()
a = source.index('    /* Linearize the no-unit decision')
b = source.index('    ord = malloc',a)
block = source[a:b]
# Move the inode-row read before the locking point: a writer registered
# immediately before lock acquisition is then omitted from the decision.
mutant = block.replace('    pthread_mutex_lock(&g_unit_mu);\n','',1).replace('    if (i == cn) {','    pthread_mutex_lock(&g_unit_mu);\n    if (i == cn) {',1)
with tempfile.TemporaryDirectory(prefix='efs-e2-mutants-') as d:
    for name,body in [('baseline',base),('read-before-lock',source[:a]+mutant+source[b:])]:
        p=Path(d)/(name+'.c');p.write_text(body)
        run=subprocess.run(['python3','tests/test_report_units_fast.py',str(p)],cwd=root,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        print(name, 'KILLED' if run.returncode else 'SURVIVED')
        print(run.stdout)
        oracle = 'allocations==0 && sorts==0 && copies==0' if name == 'baseline' else '!before_lock && n==0 && ns==0 && nh==2'
        assert run.returncode and 'SIGABRT' in run.stdout and oracle in run.stdout, (name, 'did not fail the intended runtime assertion', run.stdout)
