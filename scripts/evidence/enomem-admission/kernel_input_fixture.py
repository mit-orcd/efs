#!/usr/bin/env python3
"""Explicit disposable-root-VM fixture; no soak access or automatic admission."""
import os,socket,array,mmap,sys
from pathlib import Path
from readiness import check
root=Path(sys.argv[1]);name=sys.argv[2];scratch=root/'scratch'
import time
(scratch/(name+'.ready')).write_text(str(os.getpid()));end=time.monotonic()+10
while not (scratch/(name+'.go')).exists():
 if time.monotonic()>end:raise RuntimeError('fixture admission timeout')
 time.sleep(.05)
input=root/'input';fd=os.open(input,os.O_RDONLY)
a,b=socket.socketpair();a.sendmsg([b'x'],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[fd]))]);_,anc,_,_=b.recvmsg(1,socket.CMSG_SPACE(4));fds=array.array('i');fds.frombytes(anc[0][2]);received=fds[0]
check(os.read(received,1)==b'x','SCM_RIGHTS input');os.lseek(received,0,0);dup=os.dup(received);check(os.read(dup,1)==b'x','dup input');os.close(dup)
mapping=mmap.mmap(received,4096,access=mmap.ACCESS_READ);os.close(received);check(mapping[0]==120,'closed-FD mapping input');mapping.close();a.close();b.close()
pid=os.fork()
if pid==0:
 os.lseek(fd,0,0);check(os.read(fd,1)==b'x','inherited input');os.execv('/usr/bin/true',['/usr/bin/true'])
_,status=os.waitpid(pid,0);check(os.waitstatus_to_exitcode(status)==0,'child input/exec failed');os.close(fd)
p=scratch/('out-'+str(os.getpid()));p.write_bytes(b'x'*4096);fd=os.open(p,os.O_RDONLY);mapping=mmap.mmap(fd,4096,access=mmap.ACCESS_READ);os.close(fd);p.unlink();check(mapping[0]==120,'closed-FD mapping input');mapping.close()
