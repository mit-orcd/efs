#!/usr/bin/env python3
"""Retain local directory-lifetime controls; no live RMDIR qualification."""
from pathlib import Path
import hashlib,json,os,subprocess,sys
root=Path(__file__).resolve().parents[3];out=Path(sys.argv[1]).resolve()
if out.is_relative_to(root):raise SystemExit('external evidence required')
out.mkdir(parents=True,exist_ok=False)
sys.path.insert(0,str(root/'tests'));import csrc
module=csrc.module('meta_apply');txn=(root/'src/meta/txn.c').read_text()
oldtxn=subprocess.check_output(['git','show','00d306feaf35400913ce9c24749470b11b858164:src/meta/txn.c'],cwd=root,text=True)
host=(root/'src/server/raft_host.c').read_text()
oldrows=subprocess.check_output(['git','show','00d306feaf35400913ce9c24749470b11b858164:src/meta/meta_apply/rows.c'],cwd=root,text=True)
def fn(s,h):
 a=s.index(h);return s[a:s.index('\n}',a)+2]
controls=[
 ('baseline-parent-reduce',module,oldtxn,'tests/test_k136_parent_lifetime.py','absent parent cannot acquire a reduce'),
 ('candidate-parent',module,txn,'tests/test_k136_parent_lifetime.py',None),
 ('candidate-late-create',module,txn,'tests/test_k136_create_capture.py',None),
 ('restore-missing-parent-reduce',module,oldtxn,'tests/test_k136_parent_lifetime.py','absent parent cannot acquire a reduce'),
 ('restore-live-stamp',module.replace(fn(module,'int dir_lane_stamp('),fn(oldrows,'int dir_lane_stamp(')),txn,'tests/test_k136_create_capture.py','removed directory lane refuses captured create'),
 ('omit-retirement-marker',module.replace('ln.fenced_epoch=UINT64_MAX;ln.seq++;','ln.fenced_epoch=0;ln.seq++;'),txn,'tests/test_k136_parent_lifetime.py','ln.fenced_epoch==UINT64_MAX'),
 ('victim-version-guard',module,txn,'tests/test_k136_parent_lifetime.py','victim deletion must compare captured bytes'),
 ('victim-bitmap-lost',module,txn,'tests/test_k136_parent_lifetime.py','victim bitmap and generation are captured'),
]
for name,meta,tx,test,assertion in controls:
 mp=out/(name+'-meta.c');mp.write_text(meta);tp=out/(name+'-txn.c');tp.write_text(tx)
 env=dict(os.environ,EFS_META_SOURCE=str(mp),EFS_TXN_SOURCE=str(tp))
 hp=out/(name+'-host.c');hs=host
 original=fn(host,'static int host_rmdir_victim_prepare(')
 if name=='victim-version-guard':hs=host.replace(original,original.replace('EFS_TXN_EXCL_VALUE','EFS_TXN_EXCL'))
 if name=='victim-bitmap-lost':
  broken=original.replace('    uint8_t pay[9+EFS_META_INO_BYTES];',
      '    uint8_t copy[EFS_META_INO_BYTES];memcpy(copy,image,sizeof(copy));memset(copy+72,0,8);\n    uint8_t pay[9+EFS_META_INO_BYTES];').replace('&pn,image,','&pn,copy,')
  hs=host.replace(original,broken)
 hp.write_text(hs);env['EFS_RAFT_HOST_SOURCE']=str(hp)
 env['EFS_PARENT_ARTIFACT_DIR' if 'parent_lifetime' in test else 'EFS_K136_ARTIFACT_DIR']=str(out/(name+'-build'))
 cmd=[sys.executable,str(root/test)];p=subprocess.run(cmd,cwd=root,env=env,text=True,capture_output=True)
 (out/(name+'.json')).write_text(json.dumps({'command':cmd,'overrides':{k:v for k,v in env.items() if k in ('EFS_META_SOURCE','EFS_TXN_SOURCE','EFS_RAFT_HOST_SOURCE','EFS_PARENT_ARTIFACT_DIR','EFS_K136_ARTIFACT_DIR')},'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr},indent=2))
 print(name,'exit',p.returncode,flush=True)
 if assertion:
  if p.returncode!=1 or assertion not in p.stderr:raise SystemExit('not a semantic kill: '+name)
 elif p.returncode:raise SystemExit('candidate failed: '+name)
(out/'source-id.txt').write_text(subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True))
(out/'source-diff.patch').write_text(subprocess.check_output(['git','diff','HEAD','--','src','include','tests','Makefile'],cwd=root,text=True))
(out/'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(out))+'\n' for p in sorted(out.rglob('*')) if p.is_file() and p.name!='SHA256SUMS'))
print('local parent controls PASS; five compiled semantic mutants killed; host RMDIR/live/WAL gates NOTRUN')
