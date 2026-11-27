"""Pinned source staging, diagnostic build provenance and frozen capture reads."""
import hashlib,json,os,stat
from pathlib import Path,PurePosixPath
from containment import PinnedRoot,digest
from readiness import check
from discriminator import instrument,instrument_main,classify_bound


def file_hash(path,limit=1024**3):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        before=os.fstat(fd)
        check(stat.S_ISREG(before.st_mode) and before.st_size<=limit,'bounded regular artifact')
        h=hashlib.sha256();size=0
        for chunk in iter(lambda:os.read(fd,1024*1024),b''):
            size+=len(chunk);check(size<=limit,'growing artifact');h.update(chunk)
        after=os.fstat(fd)
        check((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==
              (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns),'artifact changed')
        return h.hexdigest()
    finally:os.close(fd)


class BuildArtifacts:
    """Input is an exported source tree, not a shared checkout or old run tree.
    Its entire contents (including imported helpers) are pinned in the grant.
    Build output is private and is included in aggregate allocation measurements.
    """
    def __init__(self,root,source_digest,build_digest,required):
        self.root=Path(root);self.source_digest=source_digest;self.build_digest=build_digest
        self.required=set(required);self.binaries={};self.generated={}
    def source_identity(self):
        with PinnedRoot(self.root/'source') as source:row=source.inventory()
        check(self.required<=set(row['files']),'source/helper inventory incomplete')
        return row
    def stage(self,allow_continue=lambda:None):
        source=self.source_identity();check(source['digest']==self.source_digest,'source digest')
        build=self.root/'build';build.mkdir(mode=0o700,exist_ok=False)
        for name,row in source['files'].items():
            allow_continue()
            rel=PurePosixPath(name)
            check(not rel.is_absolute() and '..' not in rel.parts,'source path')
            dest=build/name;dest.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
            with PinnedRoot((self.root/'source'/name).parent) as parent:
                fd=os.open(rel.name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=parent.fd)
                try:
                    info=os.fstat(fd);check(stat.S_ISREG(info.st_mode) and info.st_nlink==1,'source link/type')
                    check((stat.S_IMODE(info.st_mode)&0o777)==row['mode'],'source mode changed')
                    h=hashlib.sha256();size=0
                    with dest.open('xb') as out:
                        for chunk in iter(lambda:os.read(fd,1024*1024),b''):
                            allow_continue()
                            size+=len(chunk);check(size<=row['bytes'],'source grew');h.update(chunk);out.write(chunk)
                    check(size==row['bytes'] and h.hexdigest()==row['sha256'],'source changed during copy')
                    dest.chmod(0o700 if info.st_mode&0o111 else 0o600)
                finally:os.close(fd)
        check(self.source_identity()['digest']==self.source_digest,'source changed after staging')
        fuse=build/'src/client/efs_fuse'
        w,a=instrument((fuse/'write.c').read_text(),(fuse/'append.c').read_text())
        main=instrument_main((fuse/'main.c').read_text())
        diagnostic=build/'scripts/evidence/enomem-admission'
        capture=(diagnostic/'capture.h').read_text()
        capture='#define ENOMEM_BUILD_ID "'+self.build_digest+'"\n#define ENOMEM_SOURCE_ID "'+self.source_digest+'"\n'+capture
        outputs={'write.c':w,'append.c':a,'main.c':main,'capture.h':capture,
                 'terminal.h':(diagnostic/'terminal.h').read_text()}
        for name,text in outputs.items():(fuse/name).write_text(text)
        self.generated={name:file_hash(fuse/name) for name in outputs}
        return {'source_digest':self.source_digest,'build_digest':self.build_digest,'generated':dict(self.generated)}
    def verify_build(self):
        check(self.source_identity()['digest']==self.source_digest,'frozen source changed')
        fuse=self.root/'build/src/client/efs_fuse'
        check(all(file_hash(fuse/n)==v for n,v in self.generated.items()),'generated diagnostic changed')
        self.binaries={n:file_hash(self.root/'build'/n) for n in ('efsd','efs-fuse','efs-mgmt')}
        return {'source_digest':self.source_digest,'build_digest':self.build_digest,
                'generated':dict(self.generated),'binaries':dict(self.binaries)}
    def executable_digest(self,path):
        path=Path(path)
        check(path.parent==self.root/'build' and path.name in self.binaries,'unrecorded executable')
        expected=self.binaries[path.name];check(file_hash(path)==expected,'binary changed');return expected


class CaptureFile:
    """Hold an exclusive output inode from before spawn to post-join parsing.
    Never reopen a capture path supplied by its producer. No raw payload parsing.
    """
    def __init__(self,directory,name):
        check(name in ('client1.jsonl','client2.jsonl'),'capture name')
        self.directory=PinnedRoot(directory);self.name=name;self.closed=False
        self.write_fd=None;self.read_fd=None
        try:
            self.write_fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=self.directory.fd)
            self.read_fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=self.directory.fd)
            self.inode=os.fstat(self.write_fd).st_ino
            check(os.fstat(self.read_fd).st_ino==self.inode,'capture replaced at open')
        except BaseException:
            self.close();raise
    def collect(self,identity,exit_status):
        check(type(exit_status) is int and exit_status==0,'client did not exit cleanly')
        self.directory.verify();before=os.fstat(self.read_fd)
        current=os.stat(self.name,dir_fd=self.directory.fd,follow_symlinks=False)
        check((current.st_dev,current.st_ino)==(before.st_dev,before.st_ino) and current.st_ino==self.inode,'capture path replaced')
        check(before.st_nlink==1 and before.st_size<=512*1024,'capture size/link')
        payload=os.pread(self.read_fd,512*1024+1,0)
        after=os.fstat(self.read_fd)
        check((before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_size,after.st_mtime_ns,after.st_ctime_ns),'capture still changing')
        check(len(payload)==before.st_size,'capture short read')
        result=classify_bound(payload.decode('utf-8'),identity)
        check(result['complete'],'incomplete producer capture')
        result['requests']=json.loads(payload.splitlines()[-1])['requests']
        return result
    def close(self):
        if not self.closed:
            for fd in (self.write_fd,self.read_fd):
                if fd is not None:os.close(fd)
            self.directory.close();self.closed=True
