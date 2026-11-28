#!/usr/bin/env python3
"""Small two-view identity fixture, never the 256-operation qualification."""
import hashlib,json,os,sys
from pathlib import Path
from readiness import check
mount1,mount2,out=map(Path,sys.argv[1:]);out.mkdir(exist_ok=False)
rows=[]
for number,(writer,reader) in enumerate(((mount1,mount2),(mount2,mount1))):
 name='peer-identity-'+str(number);data=('private-peer-'+str(number)).encode()*4096
 fd=os.open(writer/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 try:
  check(os.write(fd,data)==len(data),'short peer write');os.fsync(fd);first=os.fstat(fd)
 finally:os.close(fd)
 fd=os.open(reader/name,os.O_RDONLY)
 try:
  second=os.fstat(fd);actual=os.read(fd,len(data)+1)
 finally:os.close(fd)
 check(actual==data and first.st_ino==second.st_ino and first.st_dev!=second.st_dev,'peer data/object identity')
 rows.append(dict(writer=str(writer/name),reader=str(reader/name),inode=first.st_ino,writer_device=[os.major(first.st_dev),os.minor(first.st_dev)],reader_device=[os.major(second.st_dev),os.minor(second.st_dev)],sha256=hashlib.sha256(actual).hexdigest()))
 (writer/name).unlink()
(out/'result.json').write_text(json.dumps(dict(complete=True,qualification_kind='peer-fixture',pairs=rows,natural_reproduction=False)))
