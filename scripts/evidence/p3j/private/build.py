#!/usr/bin/env python3
"""Future Linux private daemon build only: no launch, workload, remote or cleanup."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
HERE=Path(__file__).resolve().parent

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--dest',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True);ap.add_argument('--capture-prefix',required=True)
    a=ap.parse_args()
    if platform.system()!='Linux':raise SystemExit('NOTRUN: private daemon build requires Linux')
    if not re.fullmatch(r'/[A-Za-z0-9_./-]+',a.capture_prefix):raise SystemExit('capture prefix must be an absolute simple path')
    if not Path(a.capture_prefix).parent.is_dir():raise SystemExit('create the exclusive evidence directory first')
    a.out.mkdir(parents=True,exist_ok=False)
    result={'platform':platform.platform(),'verdict':'FAIL','live':'NOTRUN','p1':'NOTRUN','private_AB':'NOTRUN','affected_Stage2':'NOTRUN'}
    try:
        result['compiler']=subprocess.check_output(['cc','--version'],text=True,timeout=15)
        generation=subprocess.run([sys.executable,str(HERE/'instrument.py'),'--dest',str(a.dest)],capture_output=True,text=True,timeout=60,check=True)
        (a.out/'generation.txt').write_text(generation.stdout+generation.stderr)
        result['source']=json.loads((a.dest/'p3j-source.json').read_text())
        # The strict HELLO field is bounded; retain the full commit in the manifest.
        build_id=result['source']['source_commit'][:12]+'-p3j'
        result['build_id']=build_id
        argv=['make','-j2','efsd','CC=cc','EFS_GIT_ID='+build_id,"EXTRA_DEFS=-DEFS_PRIVATE_P3J_OUTPUT='\""+a.capture_prefix+"\"'"]
        result['argv']=argv
        with (a.out/'build.log').open('wb') as log:
            run=subprocess.run(argv,cwd=a.dest,stdout=log,stderr=subprocess.STDOUT,timeout=600)
        result['exit_code']=run.returncode
        if run.returncode:raise RuntimeError('private daemon build failed; retained build.log')
        result['efsd_sha256']=hashlib.sha256((a.dest/'efsd').read_bytes()).hexdigest()
        result['verdict']='PASS build only'
    except Exception as e:
        (a.out/'failure.txt').write_text(repr(e)+'\n');raise
    finally:(a.out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
