#!/usr/bin/env python3
"""Bounded own-child Stage A capability probe; never launches a workload."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
from stage_a_perf import Capture, attest, load_records


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True)
    a=p.parse_args();out=Path(a.output).resolve();out.mkdir(mode=0o700,exist_ok=False)
    target=Path(__file__).with_name('stage_a_probe_target.py').resolve()
    nonce=uuid.uuid4().hex;readyfile=out/'ready.json';gofile=out/'go.json'
    gate=Path('/tmp/efs-nuc-throughput-decay-gate.lock');gate.mkdir()
    owner=gate/'stage-a-owner';owner.write_text(nonce)
    child=None;capture=None;result={'qualified':False,'purpose':'own-task capability only'}
    try:
        with (out/'target.jsonl').open('x') as log:
            child=subprocess.Popen([sys.executable,str(target),'--ready',str(readyfile),'--go',str(gofile),'--nonce',nonce],stdout=log,stderr=subprocess.STDOUT)
            deadline=time.monotonic()+8
            while not readyfile.exists():
                if child.poll() is not None or time.monotonic()>deadline:raise RuntimeError('target did not arm')
                time.sleep(.02)
            ready=json.loads(readyfile.read_text());attest(ready,child.pid,nonce,target)
            capture=Capture(ready,child.pid,nonce,target,out/'capture')
            gofile.write_text(json.dumps({'nonce':nonce}))
            until=time.monotonic()+1.0
            while time.monotonic()<until:
                capture.drain();attest(ready,child.pid,nonce,target);time.sleep(.005)
            meta=capture.finish();attest(ready,child.pid,nonce,target)
            child.wait(timeout=5)
            if child.returncode:raise RuntimeError('probe target failed')
        meta,rows=load_records(out/'capture')
        samples=[r for r in rows if r['event']=='sample' and r['kind']=='context']
        pending={};pairs=0
        for r in rows:
            if r['event']=='switch':
                if r['out']:pending[r['tid']]=r['time_ns']
                elif r['tid'] in pending:
                    if r['time_ns']>pending.pop(r['tid']):pairs+=1
        usable=sum(any(0<x<0xfffffffffffff000 and x>=0xffff800000000000 for x in r['kernel_ips']) for r in samples)
        result.update(samples=len(samples),usable_kernel_callchains=usable,completed_owned_switch_pairs=pairs,lost_total=meta['lost_total'])
        if not usable or not pairs or meta['lost_total']:raise RuntimeError('probe lacks usable callchains/pairs or lost events')
        result['qualified']=True
    except Exception as e:
        result['error']=f'{type(e).__name__}: {e}'
    finally:
        if capture:capture.close_on_error()
        if child and child.poll() is None:
            # Popen still owns this unreaped child; no numeric-PID lookup or foreign signal.
            child.terminate()
            try:child.wait(timeout=3)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=2)
        if owner.exists() and owner.read_text()==nonce:owner.unlink();gate.rmdir()
        result['source_sha256']={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in Path(__file__).parent.glob('stage_a*.py')}
        (out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result))
    return 0 if result['qualified'] else 1

if __name__=='__main__':sys.exit(main())
