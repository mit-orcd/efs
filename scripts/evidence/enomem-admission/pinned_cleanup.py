"""Privilege-separated cleanup of a NEW synthetic stores tree, never soak evidence.

Requires a separately admitted root collector, an unprivileged
fixture UID, an exact pinned owner identity, and closure both before AND after
sealing. No CLI and no sudo/service invocation. Failed proof retains sealed data.
Root/admin actors are trusted; this does not defend against a malicious root.
"""
import ctypes,hashlib,json,math,os,platform,re,stat,sys,time
from pathlib import Path
from containment import PinnedRoot
from readiness import check


def open_local(parent,name):
    check(sys.platform=='linux' and platform.machine() in ('x86_64','aarch64'),'Linux openat2 cleanup required')
    class How(ctypes.Structure):
        _fields_=[('flags',ctypes.c_uint64),('mode',ctypes.c_uint64),('resolve',ctypes.c_uint64)]
    how=How(os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,0,0x01|0x04|0x08)
    libc=ctypes.CDLL(None,use_errno=True)
    fd=libc.syscall(437,parent,os.fsencode(name),ctypes.byref(how),ctypes.sizeof(how))
    if fd<0:
        code=ctypes.get_errno();raise OSError(code,os.strerror(code),name)
    return fd


def cleanup_stores(owner,nonce,fixture_uid,expected_root,closure_check,campaign_deadline,*,open_entry=open_local,clock=time.monotonic):
    """`closure_check(stage, observer_fds)` is the parent's alias-complete global collector.
    It must exempt only this root collector's pinned descriptors, and return a
    validated RETIRED_RETAINED receipt for the SAME nonce. Never pass a constant
    True or a cached before-seal result. Root-only sealing prevents the fixture
    UID from acquiring new references after the second proof.
    """
    check(os.geteuid()==0,'cleanup requires independent root collector')
    check(type(fixture_uid) is int and fixture_uid>0,'privileged fixture cannot be sealed safely')
    check(re.fullmatch('[0-9a-f]{32}',nonce) is not None,'cleanup nonce')
    owner=Path(owner)
    check(owner.name=='efs-enomem-'+nonce,'only fresh nonce owner roots are eligible')
    check(type(campaign_deadline) in (int,float) and math.isfinite(campaign_deadline),'inherited cleanup deadline required')
    deadline=min(clock()+30,campaign_deadline);sealed={};links={};count=0;owner_digest=None
    def bound():check(clock()<deadline,'cleanup deadline')
    def proof(stage,observer_fds):
        row=closure_check(stage,observer_fds)
        check(type(row) is dict and row.get('state')=='RETIRED_RETAINED' and row.get('complete') is True and
              row.get('nonce')==nonce and row.get('payload_pruned') is False and
              row.get('owner_digest')==owner_digest and tuple(row.get('root_identity',()))==tuple(expected_root),'fresh closure proof required')
    with PinnedRoot(owner) as root:
        check(tuple(expected_root)==root.identity,'cleanup owner root replaced')
        info=os.fstat(root.fd)
        check(info.st_uid==fixture_uid and stat.S_IMODE(info.st_mode)==0o700,'fresh private fixture root required')
        parent=os.stat(owner.parent,follow_symlinks=False)
        check(stat.S_ISDIR(parent.st_mode) and parent.st_uid==0 and parent.st_mode&stat.S_ISVTX,'root-owned sticky parent required')
        record_fd=os.open('owner.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=root.fd)
        try:
            raw=os.read(record_fd,4097);check(len(raw)<=4096,'owner record bound')
            record=json.loads(raw)
            check(record.get('nonce')==nonce and record.get('root')==list(root.identity) and
                  re.fullmatch('[0-9a-f]{64}',record.get('grant_digest','')),'fresh owner record mismatch')
            owner_digest=hashlib.sha256(raw).hexdigest()
        finally:os.close(record_fd)
        proof('before-seal',(root.fd,));root.verify();bound()
        # Seal the root name as well: the sticky root-owned parent then prevents
        # the fixture UID from renaming/replacing it during store cleanup.
        os.fchown(root.fd,0,0);os.fchmod(root.fd,0o700)
        stores=open_entry(root.fd,'stores')
        try:
            check(stat.S_ISDIR(os.fstat(stores).st_mode),'stores is not a directory')
            device=os.fstat(stores).st_dev
            def seal(fd,path,depth):
                nonlocal count
                bound();count+=1;check(count<=100000 and depth<=64,'cleanup tree bound')
                before=os.fstat(fd)
                check(before.st_dev==device and before.st_uid==fixture_uid,'foreign/sealed inode')
                directory=stat.S_ISDIR(before.st_mode)
                check(directory or (stat.S_ISREG(before.st_mode) and before.st_nlink==1),'link or special inode')
                # Seal directory BEFORE enumerating it. Existing child handles
                # are excluded by the second global reference proof below.
                os.fchown(fd,0,0);os.fchmod(fd,0o700 if directory else 0o600)
                sealed[path]=(before.st_dev,before.st_ino,directory)
                if directory:
                    for name in os.listdir(fd):
                        # The parent is already root-owned 0700. Inspect the
                        # directory entry, never open or chmod a link target.
                        entry=os.lstat(name,dir_fd=fd)
                        if stat.S_ISLNK(entry.st_mode):
                            bound();count+=1;check(count<=100000 and depth+1<=64,'cleanup tree bound')
                            check(entry.st_dev==device and entry.st_uid==fixture_uid and entry.st_nlink==1,'foreign or hardlinked symlink')
                            key=path+(name,)
                            links[key]=(entry.st_dev,entry.st_ino,entry.st_uid)
                            sealed[key]=(entry.st_dev,entry.st_ino,False)
                            continue
                        child=open_entry(fd,name)
                        try:seal(child,path+(name,),depth+1)
                        finally:os.close(child)
            seal(stores,(),0)
            root.verify();proof('after-seal',(root.fd,stores));bound()
            def erase(fd,path):
                bound();before=os.fstat(fd)
                check((before.st_dev,before.st_ino)==sealed[path][:2] and before.st_uid==0,'sealed identity changed')
                check(stat.S_IMODE(before.st_mode)==(0o700 if sealed[path][2] else 0o600),'sealed permissions changed')
                if not sealed[path][2]:
                    check(before.st_nlink==1,'sealed hardlink appeared');return
                names=set(os.listdir(fd));expected={p[-1] for p in sealed if len(p)==len(path)+1 and p[:-1]==path}
                check(names==expected,'sealed entries changed')
                for name in sorted(names):
                    key=path+(name,)
                    if key in links:
                        # The second global proof excluded pre-existing handles;
                        # sealed ancestors prevent the fixture UID replacing this
                        # name. Only root can race this identity check and unlink.
                        entry=os.lstat(name,dir_fd=fd)
                        check(stat.S_ISLNK(entry.st_mode) and entry.st_nlink==1 and
                              (entry.st_dev,entry.st_ino,entry.st_uid)==links[key],'sealed symlink changed')
                        os.unlink(name,dir_fd=fd)
                        continue
                    child=open_entry(fd,name)
                    try:erase(child,key)
                    finally:os.close(child)
                    # All directory ancestors are now root:root 0700. The
                    # fixture UID cannot replace this name between check/unlink.
                    if sealed[key][2]:os.rmdir(name,dir_fd=fd)
                    else:os.unlink(name,dir_fd=fd)
            erase(stores,())
            # No further deletion after restoring access to retained evidence.
            # Failure before this point leaves the tree sealed for root review.
            os.fchown(root.fd,fixture_uid,info.st_gid);os.fchmod(root.fd,0o700)
            # Keep empty root-owned stores directory and all evidence/owner files.
            return {'state':'SYNTHETIC_STORES_PRUNED','nonce':nonce,'payload_pruned':True,
                    'owner_root':list(root.identity),'sealed_inodes':count,'evidence_retained':True}
        finally:os.close(stores)
