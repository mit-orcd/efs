#!/usr/bin/env python3
"""Reuse the qualified charged-drain lifecycle with O_APPEND/write workers.
Only syscall mode changes; accounting, 16x16x2MiB fixture, deadline, release
proof, same-inode expiry, recovery/remount and closure checks stay unchanged.
"""
from pathlib import Path
source=Path(__file__).resolve().parents[1]/'k170-linux/mounted_fault.py'
s=source.read_text()
for old,new in [
 ('os.O_RDWR|os.O_CREAT|os.O_EXCL,0o600','os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_APPEND,0o600'),
 ('os.pwrite(fd,view,accepted)','os.write(fd,view)'),
 ('POSIX pwrite without O_DIRECT;','POSIX O_APPEND/write without O_DIRECT;'),
]:
 assert s.count(old)==1,(old,s.count(old))
 s=s.replace(old,new)
exec(compile(s,str(source),'exec'))
