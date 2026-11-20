import hashlib,json,subprocess,sys,os
from pathlib import Path
W=Path('/tmp/efs-U5-20261119-f49815c39');A=Path.home()/'efs-artifacts/U5-20261119/regressions';A.mkdir()
env={'HOME':str(Path.home()),'PATH':'/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin','LANG':'C','LC_ALL':'C','TMPDIR':str(W/'tmp'),'EFS_TRANSPORT':'tcp'}
rows=[]
for name in ['baseline','candidate','retain-descriptor','skip-final-fsync','hide-final-error','availability-pass','hide-final-close']:
 source=W/'src/tests/live/append_failover.py' if name=='candidate' else W/'regressions'/(name+'.py')
 compile(source.read_text(),str(source),'exec')
 cmd=['python3',str(W/'src/tests/test_append_failover_settle.py'),str(source)]
 with (A/(name+'.log')).open('xb') as f:p=subprocess.run(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=5)
 row=dict(name=name,command=cmd,returncode=p.returncode,source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),test_sha256=hashlib.sha256((W/'src/tests/test_append_failover_settle.py').read_bytes()).hexdigest(),compiled=True);rows.append(row)
 assert p.returncode==(0 if name=='candidate' else 1),row
cmd=['python3',str(W/'src/tests/test_append_failover_accounting.py')]
with (A/'accounting.log').open('xb') as f:p=subprocess.run(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=30)
rows.append(dict(name='accounting',command=cmd,returncode=p.returncode));assert not p.returncode
(A/'results.json').write_text(json.dumps(dict(python=sys.executable,python_sha256=hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),environment=env,results=rows),indent=2)+'\n')
print('PASS Linux baseline/candidate/five mutants and accounting')
