#!/usr/bin/env python3
"""One 150s mixed control with two 3s own-thread windows; outer timeout required."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid
from stage_a_perf import Capture, attest

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--probe',required=True);p.add_argument('--output',required=True);p.add_argument('--owned-root',required=True)
a=p.parse_args();probe=json.loads(Path(a.probe).read_text())
if not probe['qualified']:raise RuntimeError('probe not qualified')
base=Path(__file__).parent.resolve()
for name,digest in probe['source_sha256'].items():
    if hashlib.sha256((base/name).read_bytes()).hexdigest()!=digest:raise RuntimeError('probe source changed')
out=Path(a.output).resolve();out.mkdir(mode=0o700,exist_ok=False)
nonce=uuid.uuid4().hex;readyfile=out/'ready.json';go=out/'go.json';stop=out/'stop'
target=base/'flush_control.py';capture=None;child=None;result={'pass':False}
try:
    with (out/'measure.jsonl').open('x') as log:
        child=subprocess.Popen([sys.executable,str(target),'--owned-root',a.owned_root,'--quiet-window','owned-stage-a-quiet-window','--fragment-mix','--stage-a-ready',str(readyfile),'--stage-a-go',str(go),'--stage-a-stop',str(stop),'--stage-a-nonce',nonce],stdout=log,stderr=subprocess.STDOUT)
        deadline=time.monotonic()+8
        while not readyfile.exists():
            if child.poll() is not None or time.monotonic()>deadline:raise RuntimeError('target did not arm')
            time.sleep(.02)
        ready=json.loads(readyfile.read_text());attest(ready,child.pid,nonce,target)
        begin=time.monotonic();go.write_text(json.dumps({'nonce':nonce}))
        for start in (20,100):
            while time.monotonic()<begin+start:
                attest(ready,child.pid,nonce,target);time.sleep(.1)
            capture=Capture(ready,child.pid,nonce,target,out/f'window-{start}')
            until=time.monotonic()+3
            while time.monotonic()<until:
                capture.drain();attest(ready,child.pid,nonce,target);time.sleep(.005)
            capture.finish();attest(ready,child.pid,nonce,target);capture=None
        child.wait(timeout=max(1,begin+180-time.monotonic()))
        if child.returncode:raise RuntimeError('control failed')
    result['pass']=True
except Exception as e:
    result['error']=f'{type(e).__name__}: {e}'
finally:
    if capture:capture.close_on_error()
    if child and child.poll() is None:
        stop.write_text(nonce)
        try:child.wait(timeout=12)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:child.wait(timeout=3)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=2)
    result['source_sha256']={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in base.glob('*.py')}
    (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
sys.exit(0 if result['pass'] else 1)
