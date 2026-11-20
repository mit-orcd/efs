#!/usr/bin/env python3
"""Run meaningful lifetime mutants in the real metadata unit, without stand-ins.
macOS portable link; Linux daemon/live qualification remains separate.
"""
from pathlib import Path
import hashlib,json,subprocess,sys
root=Path(__file__).resolve().parents[3];out=Path(sys.argv[1]).resolve()
if out.is_relative_to(root):raise SystemExit('external output required')
out.mkdir(parents=True,exist_ok=False)
base='00d306feaf35400913ce9c24749470b11b858164'
rows=(root/'src/meta/meta_apply/rows.c').read_text();txn=(root/'src/meta/txn.c').read_text()
oldrows=subprocess.check_output(['git','show',base+':src/meta/meta_apply/rows.c'],cwd=root,text=True)
oldtxn=subprocess.check_output(['git','show',base+':src/meta/txn.c'],cwd=root,text=True)
def fn(s,h):
 a=s.index(h);return s[a:s.index('\n}',a)+2]
controls=[
 ('old-directory-stamp','rows',rows.replace(fn(rows,'int dir_lane_stamp('),fn(oldrows,'int dir_lane_stamp(')),
  'captured CREATE cannot land under removed parent'),
 ('absent-parent-reduce','txn',txn.replace(fn(txn,'int efs_txn_prepare_ino_delta('),fn(oldtxn,'int efs_txn_prepare_ino_delta(')),
  'first-use transaction cannot prepare a removed parent'),
 ('silently-lost-inode-fold','txn',txn.replace(fn(txn,'static int fold_reduce('),fn(oldtxn,'static int fold_reduce(')),
  'missing committed inode fold fails closed'),
]
for name,kind,text,assertion in controls:
 p=out/(name+'.c');p.write_text(text);artifact=out/(name+'-build')
 cmd=[sys.executable,str(root/'scripts/evidence/u2/portable_units.py'),str(artifact),'--test','test_meta_apply','--'+kind,str(p)]
 result=subprocess.run(cmd,cwd=root,text=True,capture_output=True)
 (out/(name+'.json')).write_text(json.dumps({'command':cmd,'exit':result.returncode,'stdout':result.stdout,'stderr':result.stderr},indent=2))
 compile_record=json.loads((artifact/'test_meta_apply-compile.json').read_text())
 runfile=artifact/'test_meta_apply-run.json'
 run=json.loads(runfile.read_text()) if runfile.exists() else {}
 print(name,'build',compile_record['exit'],'test',run.get('exit'),flush=True)
 if result.returncode!=1 or compile_record['exit'] or run.get('exit')!=1 or assertion not in run.get('stderr',''):
  raise SystemExit('mutant survived or setup/timeout failure: '+name)
 print('KILLED',assertion,flush=True)
(out/'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(out))+'\n' for p in sorted(out.rglob('*')) if p.is_file() and p.name!='SHA256SUMS'))
print('three real-metadata mutants compiled and failed semantic assertions')
