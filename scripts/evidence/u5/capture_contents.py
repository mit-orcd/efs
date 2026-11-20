#!/usr/bin/env python3
"""Read exact final bytes from U5's already-qualified, cleanly stopped stores.

This is a separately logged observation after the three workload runs, not a
replacement durability oracle. Original qualification logs were retained before
these clean restarts. No copied/foreign store is used or changed.
"""
import argparse,hashlib,importlib.util,json,os,sys,time
from pathlib import Path

W=Path('/tmp/efs-U5-20261119-f49815c39');A=Path.home()/'efs-artifacts/U5-20261119/contents'
A.mkdir()
spec=importlib.util.spec_from_file_location('u5_capture_harness',W/'src/tests/live/append_failover.py')
af=importlib.util.module_from_spec(spec);spec.loader.exec_module(af)
rows=[]
try:
 for i in (1,2,3):
  root=W/('pathfix-combined-2k-'+str(i));report=json.loads((root/'report.json').read_text())
  assert not report.get('cleanup_error') and report['integrity']=='PASS'
  expected=report['checks']['cold']['sha256']
  assert not any(os.path.ismount(root/name) for name in ('mnt','peer','mnt-cold'))
  # Retained original logs are immutable. Record originals before these new,
  # explicitly post-verdict starts append to the owned fixture's daemon logs.
  qualified={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'logs').glob('*.log')}
  (A/('run-'+str(i)+'-qualified-log-hashes.json')).write_text(json.dumps(qualified,indent=2)+'\n')
  c=af.Cluster(argparse.Namespace(root=str(root),rel=str(W/'faults'),transport='tcp',client_trace=False,port=19500,quota='8G',client_label=None))
  try:
   for n in (1,2,3):c.start_node(n)
   m=c.mount('contents')
   data=(m/'append-shared').read_bytes();digest=hashlib.sha256(data).hexdigest()
   assert digest==expected and len(data)==report['checks']['cold']['size']
   p=A/('run-'+str(i)+'-final-content.bin')
   with p.open('xb') as out:out.write(data)
   rows.append(dict(run=i,sha256=digest,bytes=len(data),expected_cold_sha256=expected,capture_time=time.time()))
  finally:c.stop_all()
finally:
 (A/'results.json').write_text(json.dumps(rows,indent=2)+'\n')
print('PASS: three exact final byte snapshots match qualified cold hashes')
