#!/usr/bin/env python3
"""Read-only bounded sampler for NEW OWNED fixtures, stdout JSONL.
No daemon, signal, mount, store-open/replay, fault knob or cleanup action.
One --store per member; one --endpoint per member (same order).
Run beside a bounded workload only after host inspection and cooperative lock.
Records physical classes and raw raft-status progress, NOT command-byte counts.
Usage: raft_growth_sample.py --store RUN/c/n1 --endpoint 127.0.0.1:PORT
  --mgmt ./efs-mgmt --seconds 1000 --interval 30 > OUT/samples.jsonl
Record workload phase timestamps/acks independently on the same monotonic clock.
"""
import argparse, json, os, stat, subprocess, time
from pathlib import Path

def layout(store):
    totals = {}
    files = {}
    errors = []
    for base, dirs, names in os.walk(store, followlinks=False):
        dirs[:] = [d for d in dirs if not (Path(base)/d).is_symlink()]
        for name in names:
            path = Path(base)/name
            rel = str(path.relative_to(store))
            try:
                s = path.lstat()
                if not stat.S_ISREG(s.st_mode): continue
                if rel.endswith('/raft.log'): category = 'raft_log'
                elif rel.endswith('/raft.log.new'): category = 'raft_rotation_image'
                elif '/snap-' in rel: category = 'snapshot'
                elif rel.startswith('mdraft/kv/'): category = 'kv_wal' if name == 'wal' else 'kv_other'
                elif rel.startswith('data/'): category = 'data'
                else: category = 'other'
                t = totals.setdefault(category, dict(bytes=0, allocated=0, files=0))
                t['bytes'] += s.st_size; t['allocated'] += s.st_blocks*512; t['files'] += 1
                if category not in ('data', 'kv_other'):
                    files[rel] = dict(bytes=s.st_size, allocated=s.st_blocks*512, inode=s.st_ino, mtime_ns=s.st_mtime_ns)
            except OSError as e: errors.append(dict(path=rel, errno=e.errno))
    return dict(totals=totals, files=files, errors=errors)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--store', type=Path, action='append', required=True)
    p.add_argument('--endpoint', action='append', required=True)
    p.add_argument('--mgmt', type=Path, required=True)
    p.add_argument('--seconds', type=float, default=1000)
    p.add_argument('--interval', type=float, default=30)
    a = p.parse_args()
    if len(a.store)!=len(a.endpoint) or not 0<a.seconds<=1200 or a.interval<10:
        p.error('matching stores/endpoints, 0<seconds<=1200, interval>=10 required')
    start=time.monotonic(); end=start+a.seconds; nxt=start
    while time.monotonic()<end:
        for store,ep in zip(a.store,a.endpoint):
            row=dict(wall_ns=time.time_ns(), monotonic=time.monotonic(), elapsed=time.monotonic()-start,
                     store=str(store.resolve()), endpoint=ep, layout=layout(store))
            try:
                r=subprocess.run([str(a.mgmt.resolve()),'raft-status',ep],capture_output=True,text=True,timeout=5)
                row['raft_status']=dict(rc=r.returncode, stdout=r.stdout, stderr=r.stderr)
            except subprocess.TimeoutExpired: row['raft_status']=dict(timeout=True)
            print(json.dumps(row,sort_keys=True),flush=True)
        nxt+=a.interval
        time.sleep(max(0,min(nxt,end)-time.monotonic()))

if __name__=='__main__': main()
