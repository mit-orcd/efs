#!/usr/bin/env python3
"""Retain original direct-drain regression and compiled close-state mutants.
No daemon/snapshot/sanitizer qualification. Output must be fresh and outside Git.
"""
from pathlib import Path
import hashlib, json, os, subprocess, sys
root=Path(__file__).resolve().parents[3];out=Path(sys.argv[1]).resolve()
if out.is_relative_to(root):raise SystemExit('raw evidence must be outside Git')
out.mkdir(parents=True,exist_ok=False)
base='00d306feaf35400913ce9c24749470b11b858164'
path=root/'src/server/raft_host.c';current=path.read_text()
header=(root/'include/efs/session.h').read_text()
baseline=subprocess.check_output(['git','show',base+':src/server/raft_host.c'],cwd=root,text=True)
oldheader=out/'baseline-session.h';oldheader.write_bytes(subprocess.check_output(['git','show',base+':include/efs/session.h'],cwd=root))
mutants=[
 ('baseline',baseline,None,'direct foreign lane drain'),
 ('candidate',current,None,None),
 ('restore-drain',current.replace('    wr64be(identity,gen);wr64be(identity+28,index);',
     '    rc=efs_meta_apply_append_drain_file(h->kv,ino);if(rc!=EFS_OK)return rc;\n    wr64be(identity,gen);wr64be(identity+28,index);'),None,'direct foreign lane drain'),
 ('late-owner-guard',current.replace('        rc=host_lease_close_guard(h,ino);\n        if(rc==EFS_OK)rc = efs_lease_close(h->kv, ino, gen, uuid, epoch);',
     '        rc = efs_lease_close(h->kv, ino, gen, uuid, epoch);\n        if(rc==EFS_OK)rc=host_lease_close_guard(h,ino);'),None,'writes==before'),
 ('reused-close-identity',current.replace('wr64be(identity+28,index)','wr64be(identity+28,1)'),None,'rd64be(value+28)==41'),
 ('no-prelog-retirement',current.replace('!efs_md_cmd_applicable(cmd[0]) || efs_md_close_command_retired(cmd,clen) ||','!efs_md_cmd_applicable(cmd[0]) ||'),None,'host_tag_bad'),
 ('client-domain-alias',current,header.replace('(epoch || !uuid)','(epoch || uuid || !uuid)'),'!efs_close_step_identity_valid(value)'),
 ('no-applied-lock-wakeup',current.replace('if(rc==EFS_OK && cmd[45]==EFS_CLOSE_STEP_LOCKS)', 'if(0 && rc==EFS_OK && cmd[45]==EFS_CLOSE_STEP_LOCKS)'),None,'applied lock phase wakes waiters'),
]
for name,source,include,assertion in mutants:
 if name not in ('baseline','candidate','client-domain-alias') and source==current:raise SystemExit('mutation did not change source '+name)
 p=out/(name+'.c');p.write_text(source)
 env=dict(os.environ,EFS_RAFT_HOST_SOURCE=str(p),EFS_CLOSE_ARTIFACT_DIR=str(out/(name+'-build')))
 if include:
  inc=out/(name+'-include/efs');inc.mkdir(parents=True);(inc/'session.h').write_text(include)
  env['CC']=env.get('CC','cc')+' -I'+str(inc.parent)
 command=[sys.executable,str(root/'tests/test_close_effects.py')]
 result=subprocess.run(command,cwd=root,text=True,capture_output=True,env=env)
 (out/(name+'.json')).write_text(json.dumps({'command':command,'source':str(p),
  'environment':{k:env[k] for k in ('EFS_RAFT_HOST_SOURCE','EFS_CLOSE_ARTIFACT_DIR','CC') if k in env},
  'exit':result.returncode,'stdout':result.stdout,'stderr':result.stderr},indent=2))
 print(name,'exit',result.returncode,flush=True)
 if assertion is None:
  if result.returncode:raise SystemExit('candidate failed')
 elif result.returncode!=1 or assertion not in result.stderr:
  raise SystemExit('baseline/mutant survived or SETUP failed: '+name)
 else:print('semantic assertion:',assertion,flush=True)
(out/'source-id.txt').write_text(subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True))
(out/'source-diff.patch').write_text(subprocess.check_output(['git','diff','HEAD','--','src','include','tests','Makefile'],cwd=root,text=True))
(out/'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(out))+'\n'
 for p in sorted(out.rglob('*')) if p.is_file() and p.name!='SHA256SUMS'))
print('baseline semantic FAIL; candidate PASS; six compiled mutants killed; Linux/live NOTRUN')
