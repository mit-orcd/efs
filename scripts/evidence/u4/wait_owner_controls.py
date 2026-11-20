#!/usr/bin/env python3
"""Run bounded retained-owner controls; actual client bodies, transport seam.
Usage: python3 scripts/evidence/u4/wait_owner_controls.py NEW_OUTSIDE_GIT_DIRECTORY
Compiler failures/timeouts never count as mutant kills. Retain every artifact.
"""
from pathlib import Path
import hashlib,json,os,subprocess,sys
root=Path(__file__).resolve().parents[3];out=Path(sys.argv[1]).resolve()
if out.exists() or out==root or root in out.parents:raise SystemExit('new raw directory outside repository required')
out.mkdir(parents=True);source=(root/'src/client/inode_rpc.c').read_text();(out/'client-source.c').write_text(source)
records=[]
def run(name,extra,kill=False):
 env={**os.environ,**extra,'EFS_U4_RAW_DIR':str(out/name)};cmd=[sys.executable,'tests/test_u4_wait_owner.py'];r=subprocess.run(cmd,cwd=root,env=env,capture_output=True,text=True,timeout=5);(out/(name+'-driver.log')).write_text(r.stdout+r.stderr)
 p=out/name/'record.json';detail=json.loads(p.read_text()) if p.exists() else {};assertion='Assertion' in (p.parent/'run.log').read_text() if (p.parent/'run.log').exists() else False
 rec={'name':name,'command':cmd,'env':extra,'driver_exit':r.returncode,'build_exit':detail.get('build_exit'),'run_exit':detail.get('run_exit'),'pass':r.returncode==0 if not kill else detail.get('build_exit')==0 and detail.get('run_exit')==-6 and assertion};records.append(rec);(out/'runs.json').write_text(json.dumps(records,indent=2)+'\n');print(name,rec['pass'],flush=True)
def mutant(name,scope,old,new):
 a=source.index(scope);b=source.index('\n}',a)+2;s=source[a:b];assert old in s;changed=source[:a]+s.replace(old,new,1)+source[b:];p=out/(name+'.c');p.write_text(changed);run(name,{'EFS_U4_WAIT_CLIENT_SOURCE':str(p)},True)
run('candidate',{});run('asan',{'EFS_TEST_SANITIZE':'1'});run('tsan',{'EFS_TEST_TSAN':'1'})
mutant('unknown_retires','int efs_client_wait_resume(','if(!known)return rc==EFS_OK?EFS_ERR_BUSY:rc;','if(!known)return wait_request_complete(r,rc);')
mutant('cancel_not_sticky','int efs_client_wait_cancel(','r->cancel_requested=1;','/* omit sticky cancellation */')
mutant('ignore_deadline','int efs_client_wait_resume(','if(efs_client_rpc_past_deadline())return EFS_ERR_NET;','if(0 && efs_client_rpc_past_deadline())return EFS_ERR_NET;')
mutant('reset_unknown','int efs_client_wait_reset(','if(r->active && !r->complete)return EFS_ERR_BUSY;','/* drop unresolved owner */')
mutant('bad_proof','int efs_client_wait_resume(','if(known!=1 || (rc!=EFS_OK','if((rc!=EFS_OK')
mutant('never_retire','static int wait_request_complete(','opid_end(r->slot);','if(r->slot<0)opid_end(r->slot);')
(out/'source.json').write_text(json.dumps({'head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),'client_sha256':hashlib.sha256(source.encode()).hexdigest(),'header_sha256':hashlib.sha256((root/'src/client/client_internal.h').read_bytes()).hexdigest(),'unchanged':source==(root/'src/client/inode_rpc.c').read_text()},indent=2)+'\n')
(out/'SHA256SUMS').write_text('\n'.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(out)) for p in sorted(out.rglob('*')) if p.is_file() and p.name!='SHA256SUMS')+'\n')
raise SystemExit(0 if all(r['pass'] for r in records) else 1)
