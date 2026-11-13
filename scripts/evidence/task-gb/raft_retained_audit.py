#!/usr/bin/env python3
"""Read-only audit of a STOPPED member directory. Does not use EFS store APIs.
Hashes the Raft file, reports replay-derived logical history and physical mdraft
file sizes. Hashing and parsing run sequentially. Caller handles host gate and
checks for active processes using this fixture; never run against live stores.
Usage: raft_retained_audit.py MEMBER_DIRECTORY
"""
import hashlib, json, os, stat, sys, time
from pathlib import Path
from raft_log_readonly import LogReader

def main():
    node=Path(sys.argv[1]);raft=node/'mdraft/log/raft.log'
    start=raft.stat();files={}
    for base,dirs,names in os.walk(node/'mdraft',followlinks=False):
        dirs[:]=[d for d in dirs if not (Path(base)/d).is_symlink()]
        for name in names:
            p=Path(base)/name;s=p.lstat()
            if stat.S_ISREG(s.st_mode):
                files[str(p.relative_to(node/'mdraft'))]=dict(bytes=s.st_size,allocated=s.st_blocks*512,mtime_ns=s.st_mtime_ns)
    log=LogReader().sample(raft)
    h=hashlib.sha256()
    with raft.open('rb') as f:
        while b:=f.read(1<<20):h.update(b)
    end=raft.stat()
    assert (start.st_ino,start.st_size,start.st_mtime_ns)==(end.st_ino,end.st_size,end.st_mtime_ns),'fixture changed during audit'
    assert log['stable_during_read'],'fixture changed during read'
    print(json.dumps(dict(node=str(node),wall_ns=time.time_ns(),mdraft_bytes=sum(x['bytes'] for x in files.values()),
                         files=files,raft_sha256=h.hexdigest(),log=log),sort_keys=True))

if __name__=='__main__':main()
