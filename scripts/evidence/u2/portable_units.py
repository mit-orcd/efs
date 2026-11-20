#!/usr/bin/env python3
"""Link real metadata/KV/Raft sources on macOS without daemon-only log_ts/RDMA.
No stand-ins. This is not make all/test, Linux daemon or sanitizer qualification.
Retains exact commands, source/header hashes, binaries and exits outside Git.
"""
from pathlib import Path
import argparse,hashlib,json,os,shlex,subprocess,time
root=Path(__file__).resolve().parents[3]
p=argparse.ArgumentParser();p.add_argument('output',type=Path)
p.add_argument('--test',action='append',choices=('test_meta_apply','test_session','test_txn'))
p.add_argument('--rows',type=Path);p.add_argument('--txn',type=Path)
p.add_argument('--case',action='append')
p.add_argument('--program',type=Path,help='external C fixture; requires exactly one --test budget')
a=p.parse_args();out=a.output.resolve()
if a.program and (not a.test or len(a.test)!=1):p.error('--program requires exactly one --test')
if out.is_relative_to(root):raise SystemExit('evidence must be outside Git')
out.mkdir(parents=True,exist_ok=False)
common=['common','telemetry','metrics','checksum','settings','publication','publication_ack','membership',
 'member_view','placement','request_receipt','protocol','frag_record','pack_ledger','packed_segment',
 'packed_reader','batch_obs','version','record_decode','session_revoke']
sources=[p for d in ('src/meta','src/meta/meta_apply','src/kv','src/raft') for p in sorted((root/d).glob('*.c'))]
sources += [root/f'src/common/{n}.c' for n in common]
sources += [root/'src/sim/opid.c',root/'deps/blake3/blake3.c',root/'deps/blake3/blake3_dispatch.c',root/'deps/blake3/blake3_portable.c']
if a.rows:sources=[a.rows.resolve() if x==root/'src/meta/meta_apply/rows.c' else x for x in sources]
if a.txn:sources=[a.txn.resolve() if x==root/'src/meta/txn.c' else x for x in sources]
budget={'test_meta_apply':5,'test_session':30,'test_txn':30}
flags=['-O1','-g','-std=c99','-D_GNU_SOURCE','-DBLAKE3_USE_NEON=0','-I'+str(root/'include'),
 '-I'+str(root/'src/common'),'-I'+str(root/'src/meta/meta_apply'),'-I'+str(root/'deps/blake3'),'-pthread','-Wl,-dead_strip']
tracked=subprocess.check_output(['git','ls-files','src','include','tests','Makefile'],cwd=root,text=True).splitlines()
inputs=sorted(set([root/x for x in tracked]+sources+([a.program.resolve()] if a.program else [])))
hashes={str(x):hashlib.sha256(x.read_bytes()).hexdigest() for x in inputs if x.is_file()}
(out/'source-hashes.json').write_text(json.dumps(hashes,indent=2))
(out/'source-id.txt').write_text(subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True))
(out/'source-diff.patch').write_text(subprocess.check_output(['git','diff','HEAD','--','src','include','tests','Makefile'],cwd=root,text=True))
failed=False
for test in a.test or ['test_meta_apply','test_session','test_txn']:
 binary=out/test
 cmd=shlex.split(os.environ.get('CC','cc'))+flags+[str(a.program.resolve() if a.program else root/'tests'/(test+'.c'))]+[str(x) for x in sources]+['-o',str(binary)]
 print('COMPILE',test,flush=True);start=time.monotonic();p=subprocess.run(cmd,text=True,capture_output=True)
 (out/(test+'-compile.json')).write_text(json.dumps({'command':cmd,'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr,'elapsed':time.monotonic()-start},indent=2))
 changed=[name for name,value in hashes.items() if hashlib.sha256(Path(name).read_bytes()).hexdigest()!=value]
 if changed:
  (out/(test+'-source-changed.json')).write_text(json.dumps(changed,indent=2));failed=True
  print('SETUP FAIL: source changed during compilation',test,flush=True);continue
 if p.returncode:
  failed=True;print('SETUP FAIL',test,p.returncode,p.stderr[-1200:],flush=True);continue
 cmd=[str(binary)]+(a.case or []);start=time.monotonic()
 try:
  p=subprocess.run(cmd,text=True,capture_output=True,timeout=budget[test]);result={'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
 except subprocess.TimeoutExpired as e:
  result={'exit':124,'stdout':str(e.stdout),'stderr':str(e.stderr),'timeout':budget[test]}
 result.update(command=cmd,elapsed=time.monotonic()-start,binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
 (out/(test+'-run.json')).write_text(json.dumps(result,indent=2));print('RUN',test,result,flush=True)
 failed |= bool(result['exit'])
(out/'SHA256SUMS').write_text(''.join(hashlib.sha256(x.read_bytes()).hexdigest()+'  '+str(x.relative_to(out))+'\n' for x in sorted(out.rglob('*')) if x.is_file()))
raise SystemExit(1 if failed else 0)
