import subprocess,json,time
from pathlib import Path
R=Path('/tmp/efs-four-timeouts-20261122'); S=R/'qualification-5e6b7f0b1'; O=Path.home()/'efs-artifacts/four-timeouts-20261122/integration-hygiene-memory-gates';O.mkdir();rows=[]
configs=[('default250','250M',131072000,[]),('default64','64M',33554432,[]),('small-override','250M',100663296,['EFS_DCACHE_HARD_BYTES=33554432','EFS_DCACHE_DRAIN_BYTES=33554432','EFS_DCACHE_READ_BYTES=33554432']),('skew-override','250M',131072000,['EFS_DCACHE_HARD_BYTES=33554432','EFS_DCACHE_DRAIN_BYTES=1073741824','EFS_DCACHE_READ_BYTES=33554432'])]
for label,cap,bound,env in configs:
 unit='efs-four-timeouts-20261122-integrated-hygiene-'+label
 cmd=['systemd-run','--user','--wait','--pipe','--unit='+unit,'-p','MemoryMax='+cap,'-p','RuntimeMaxSec=30','-p','LimitCORE=0','-p','KillMode=control-group']+['--setenv='+x for x in env]+[str(S/'tests/test_bufpool_cgroup'),str(bound)]+(['keep-env'] if env else [])
 p=subprocess.run(cmd,capture_output=True,text=True,timeout=45);(O/(label+'.log')).write_text(p.stdout+p.stderr);rows.append({'label':label,'command':cmd,'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr})
for name in ['test_buf_memory_limit','test_bufpool']:
 cmd=['systemd-run','--user','--wait','--pipe','--unit=efs-four-timeouts-20261122-integrated-hygiene-memcheck-'+name.replace('_','-'),'-p','MemoryMax=2G','-p','RuntimeMaxSec=180','-p','KillMode=control-group','valgrind','--leak-check=full','--show-leak-kinds=definite','--errors-for-leak-kinds=definite','--error-exitcode=86','--log-file='+str(O/(name+'-memcheck.log')),str(S/'tests'/name)]
 p=subprocess.run(cmd,capture_output=True,text=True,timeout=200);(O/(name+'.log')).write_text(p.stdout+p.stderr);rows.append({'label':name,'command':cmd,'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr})
(O/'result.json').write_text(json.dumps({'source':'5e6b7f0b1','rows':rows},indent=2));print(json.dumps(rows),flush=True)
assert all(r['exit']==0 for r in rows)
assert all('ERROR SUMMARY: 0 errors' in (O/(name+'-memcheck.log')).read_text() for name in ['test_buf_memory_limit','test_bufpool'])
