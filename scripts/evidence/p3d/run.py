#!/usr/bin/env python3
"""Bounded stub COMMIT census. Run from any directory; no daemons or mounts.
Outputs must be outside the repository. No storage payloads are generated.
"""
import argparse, hashlib, json, os, platform, shlex, subprocess
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--sanitize',action='store_true');p.add_argument('--tsan',action='store_true');a=p.parse_args();assert not (a.sanitize and a.tsan)
root=Path(__file__).resolve().parents[3];out=a.out.resolve()
assert not out.is_relative_to(root)
out.mkdir(parents=True,exist_ok=False)
flags=['-O2','-g','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-pthread','-Iinclude','-Isrc/client','-include','scripts/evidence/p3d/mac-cond.h']
if a.sanitize:flags+=['-fsanitize=address,undefined','-fno-omit-frame-pointer']
if a.tsan:flags+=['-fsanitize=thread','-fno-omit-frame-pointer']
env=dict(os.environ)
if platform.system()=='Darwin':env['ASAN_OPTIONS']='detect_leaks=0'
results={'base':subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),'platform':platform.platform(),'sanitize':a.sanitize,'tsan':a.tsan,'verdict':'FAIL','commands':[],'hashes':{}}
for f in ['src/client/data_commit.c','tests/test_data_commit.c','scripts/evidence/p3d/probe.c','scripts/evidence/p3d/mac-cond.h']:
 results['hashes'][f]=hashlib.sha256((root/f).read_bytes()).hexdigest()
def run(cmd,label,timeout=30):
 r=subprocess.run(cmd,cwd=root,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
 (out/(label+'.log')).write_text(r.stdout)
 results['commands'].append({'command':cmd,'exit':r.returncode,'label':label});assert r.returncode==0,(label,r.stdout)
 return r.stdout
try:
 for name,src in [('probe','scripts/evidence/p3d/probe.c'),('unit','tests/test_data_commit.c'),('index','tests/test_data_commit_index.c')]:
  run(shlex.split(os.environ.get('CC','cc'))+flags+[src,'src/client/progress.c','-o',str(out/name)],'build-'+name,90)
  results['hashes'][name]=hashlib.sha256((out/name).read_bytes()).hexdigest()
 for case in ['arrival','incarnation','deadlines','replies']:print(run([str(out/'probe'),case],case).strip())
 run([str(out/'unit')],'unit',30);run([str(out/'index')],'index',30)
 if not (a.sanitize or a.tsan):
  for rep in range(3):
   for delay in (0,1000):
    for concurrency in (1,4,8):
     print(run([str(out/'probe'),str(concurrency),str(delay)],f'bench-{rep}-{delay}-{concurrency}').strip())
 results['verdict']='PASS'
finally:
 (out/'results.json').write_text(json.dumps(results,indent=2)+'\n')
