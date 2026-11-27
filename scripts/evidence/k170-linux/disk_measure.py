#!/usr/bin/env python3
"""Count allocated inode blocks under owned native roots, excluding mounted views.
No symlink following; one guarded entry-absence recheck, no traversal retry.
Parent enforces the unchanged 15s process ceiling.
Exit 0 OK; 75 RETRY_MISSING (no usable total); 1 ERROR (no usable total).
"""
import argparse
import ctypes
import platform
import errno
import json
import os
import re
import select
import stat
import sys

class ScanError(Exception):
    def __init__(self,kind,path,operation,message,number=None):
        self.kind,self.path,self.operation,self.message,self.number=kind,str(path),operation,message,number
        super().__init__(message)
class Missing(ScanError): pass

def absolute(path):
    # Deliberately lexical: resolve()/realpath() could follow an untrusted view.
    return os.path.abspath(os.path.normpath(os.fspath(path)))
def within(path,base): return path==base or path.startswith(base.rstrip(os.sep)+os.sep)
def unescape(value): return re.sub(r'\\([0-7]{3})',lambda m:chr(int(m.group(1),8)),value)

def parse_mountinfo(text):
    entries={}
    for line in text.splitlines():
        left,sep,right=line.partition(' - ')
        a,b=left.split(),right.split()
        if not sep or len(a)<6 or len(b)<3 or not a[0].isdigit() or not a[1].isdigit() or not re.fullmatch(r'\d+:\d+',a[2]):
            raise ValueError('malformed mountinfo record')
        mount=unescape(a[4])
        if not mount.startswith('/') or '\x00' in mount:raise ValueError('nonabsolute/invalid mount point')
        mount=absolute(mount)
        entries.setdefault(mount,set()).add(b[0])
    if not entries:raise ValueError('empty mountinfo')
    return entries

class PollMountReader:
    """Linux mountinfo event cache; no elapsed-time window or unchecked reload.

    mounts_poll consumes the namespace event when polled, not when read.
    Poll before and after every full read so an intervening change forces a
    fresh read. Eight unstable reads fail closed instead of delaying forever.
    """
    def __init__(self,file,poller=None):
        self.file=file;self.fd=file.fileno();self.text=None;self.reads=0
        self.poller=select.poll() if poller is None else poller
        self.poller.register(self.fd,select.POLLPRI|select.POLLERR)
    def changed(self):
        try:events=self.poller.poll(0)
        except OSError as e:
            raise ScanError('MOUNTINFO','/proc/self/mountinfo','poll',str(e),e.errno) from e
        changed=False
        for fd,event in events:
            if fd!=self.fd or not event or event & ~(select.POLLPRI|select.POLLERR):
                raise ScanError('MOUNTINFO','/proc/self/mountinfo','poll','invalid mountinfo poll event: '+repr((fd,event)))
            changed=True
        return changed
    def __call__(self):
        changed=self.changed()
        if self.text is not None and not changed:return self.text
        for _ in range(8):
            self.file.seek(0);text=self.file.read();self.reads+=1
            if not self.changed():
                self.text=text
                return text
        raise ScanError('MOUNTINFO','/proc/self/mountinfo','poll','mount topology did not stabilize after eight reads')

# Linux x86_64 ABI only. Unsupported platforms/syscalls fail closed.
O_PATH=0x200000
class OpenHow(ctypes.Structure):
    _fields_=[('flags',ctypes.c_uint64),('mode',ctypes.c_uint64),('resolve',ctypes.c_uint64)]
_syscall=None
def open_child(parent,name,flags):
    global _syscall
    if sys.platform!='linux' or platform.machine()!='x86_64':
        raise OSError(errno.ENOSYS,'openat2 guard requires Linux x86_64')
    if not name or name=='..' or '/' in name or '\x00' in name:
        raise OSError(errno.EINVAL,'child must be one directory entry')
    if _syscall is None:
        libc=ctypes.CDLL(None,use_errno=True)
        _syscall=libc.syscall;_syscall.restype=ctypes.c_long
    how=OpenHow(flags,0,0x01|0x04) # NO_XDEV | NO_SYMLINKS
    result=_syscall(ctypes.c_long(437),ctypes.c_int(parent),ctypes.c_char_p(os.fsencode(name)),ctypes.byref(how),ctypes.c_size_t(ctypes.sizeof(how)))
    if result<0:
        number=ctypes.get_errno();raise OSError(number,os.strerror(number),name)
    return result

class Mounts:
    def __init__(self,reader,roots):
        self.reader,self.roots=reader,roots;self.previous=None;self.excluded=();self.blocked_roots=();self.skipped={};self.refreshes=0;self.changes=0
    def refresh(self,fresh=False):
        if fresh and isinstance(self.reader,PollMountReader):self.reader.text=None
        try:text=self.reader()
        except (OSError,UnicodeError) as e:raise ScanError('MOUNTINFO','/proc/self/mountinfo','read',str(e),getattr(e,'errno',None)) from e
        self.refreshes+=1
        if text!=self.previous:
            try:entries=parse_mountinfo(text)
            except ValueError as e:raise ScanError('MOUNTINFO','/proc/self/mountinfo','parse',str(e)) from e
            # Scope the mount table only when it changes. The hot check no
            # longer loops over unrelated mounts or compares every scan root.
            roots=set(self.roots);excluded=[];blocked=[]
            for mount,types in entries.items():
                prefix=mount.rstrip(os.sep)+os.sep
                if any(t.startswith('fuse') for t in types) and any(within(root,mount) for root in roots):
                    blocked.append((mount,prefix))
                if mount not in roots and any(within(mount,root) for root in roots):
                    excluded.append((mount,prefix,sorted(types)))
            self.excluded=tuple(excluded);self.blocked_roots=tuple(blocked)
            if self.previous is not None:self.changes+=1
            self.previous=text
    def check(self,path,fresh=False):
        # Check BEFORE each filesystem operation; CLI polls, then reloads on change.
        self.refresh(fresh)
        for mount,prefix in self.blocked_roots:
            if path==mount or path.startswith(prefix):
                raise ScanError('ROOT_ON_FUSE',path,'mount-check','owned root is at or inside a FUSE view')
        for mount,prefix,types in self.excluded:
            if path==mount or path.startswith(prefix):
                # A missed unmount notification must not hide native data.
                if not fresh and isinstance(self.reader,PollMountReader):return self.check(path,fresh=True)
                self.skipped[mount]=types
                return False
        return True

def fs_call(operation,path,fn):
    try:return fn()
    except FileNotFoundError as e:
        raise Missing('MISSING',path,operation,str(e),e.errno) from e
    except OSError as e:
        raise ScanError('FILESYSTEM',path,operation,str(e),e.errno) from e

def scan(roots,mount_reader):
    """mount_reader injection exists for LOCAL tests; CLI always uses /proc/self."""
    roots=[absolute(r) for r in roots]
    if not roots or len(set(roots))!=len(roots):raise ScanError('ROOTS','','validate','distinct nonempty roots required')
    if any(within(a,b) or within(b,a) for i,a in enumerate(roots) for b in roots[i+1:]):
        raise ScanError('ROOTS','','validate','overlapping roots refused; supply disjoint owned roots')
    mounts=Mounts(mount_reader,roots);kernel_excluded=set();seen=set();total=0;count=0;duplicates=0;per_root={}
    vanished_count=0;vanished_samples=[];entry_rechecks=0
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|getattr(os,'O_CLOEXEC',0)
    def open_root(root):
        # Component-at-a-time opens never follow symlink ancestors. Child walks
        # remain relative to held native directory descriptors, not mutable paths.
        fd=fs_call('open-root','/',lambda:os.open('/',flags))
        prefix=os.sep
        try:
            for part in root.split(os.sep)[1:]:
                if not part:continue
                prefix=os.path.join(prefix,part)
                if not mounts.check(prefix,fresh=True):raise ScanError('ROOT_BEHIND_MOUNT',root,'open-root','owned root crosses an excluded view')
                next_fd=fs_call('open-root',prefix,lambda n=part:os.open(n,flags,dir_fd=fd))
                os.close(fd);fd=next_fd
            return fd
        except BaseException:
            os.close(fd);raise
    def guarded_child(parent,name,path,open_flags):
        try:return open_child(parent,name,open_flags)
        except OSError as e:
            if e.errno==errno.EXDEV:
                kernel_excluded.add(path)
                return None
            # Preserve exact ENOENT-only retry policy; no openat fallback.
            return fs_call('openat2',path,lambda:raise_oserror(e))
    def raise_oserror(error):raise error
    def entry_metadata(parent,name,path):
        # Only a listed child's initial metadata lookup may confirm absence.
        # Root opens, directory reopens/scandir and descriptor errors keep their
        # original fail-closed behavior. Never use an unguarded path stat/exists.
        nonlocal vanished_count,entry_rechecks
        metadata_flags=O_PATH|os.O_NOFOLLOW|getattr(os,'O_CLOEXEC',0)
        try:return guarded_child(parent,name,path,metadata_flags)
        except Missing:
            entry_rechecks+=1
        def require_linked_parent():
            st=fs_call('fstat-entry-parent',path,lambda:os.fstat(parent))
            if st.st_nlink==0:
                raise Missing('MISSING',path,'entry-parent','parent directory was unlinked',errno.ENOENT)
        require_linked_parent()
        if not mounts.check(path,fresh=True):return None
        try:return guarded_child(parent,name,path,metadata_flags)
        except Missing:
            # Both single-component lookups relative to a held native parent
            # reported ENOENT. A detached parent is not evidence of leaf absence.
            require_linked_parent()
            vanished_count+=1
            if len(vanished_samples)<16:vanished_samples.append(path)
            return None
    def charge(path,st,device):
        nonlocal total,count,duplicates
        if st.st_dev!=device:raise ScanError('DEVICE_CHANGED',path,'stat','unlisted/cross-device entry; mount topology may have changed')
        if not hasattr(st,'st_blocks') or st.st_blocks<0:raise ScanError('BLOCKS',path,'stat','allocated block count unavailable/invalid')
        identity=(st.st_dev,st.st_ino)
        if identity in seen:duplicates+=1;return None
        seen.add(identity);allocated=st.st_blocks*512;total+=allocated;count+=1
        return allocated
    def visit_dir(fd,path,st,device):
        if not mounts.check(path):return 0
        own=charge(path,st,device)
        if own is None:return 0
        subtotal=own
        if not mounts.check(path):return subtotal  # immediately before scandir
        def names():
            # Never DirEntry.stat/is_dir. scandir's fd anchors traversal to the
            # already-open native directory even if a path is replaced later.
            with os.scandir(fd) as entries:return [e.name for e in entries]
        children=fs_call('scandir',path,names)
        for name in children:
            child=os.path.join(path,name)
            if not mounts.check(child):continue  # before stat, including new parent mounts
            metadata_fd=entry_metadata(fd,name,child)
            if metadata_fd is None:continue
            try:
                mounts.refresh()
                child_st=fs_call('fstat-child',child,lambda:os.fstat(metadata_fd))
            finally:os.close(metadata_fd)
            if stat.S_ISDIR(child_st.st_mode):
                if not mounts.check(child):continue  # before open as well
                child_fd=guarded_child(fd,name,child,flags)
                if child_fd is None:continue
                try:
                    if not mounts.check(child):continue
                    opened=fs_call('fstat',child,lambda:os.fstat(child_fd))
                    if (opened.st_dev,opened.st_ino)!=(child_st.st_dev,child_st.st_ino):
                        raise ScanError('ENTRY_CHANGED',child,'open-directory','directory changed between stat and open')
                    subtotal+=visit_dir(child_fd,child,opened,device)
                finally:os.close(child_fd)
            else:
                value=charge(child,child_st,device)
                if value is not None:subtotal+=value  # symlink itself, never its target
        return subtotal
    for root in roots:
        if not mounts.check(root,fresh=True):raise ScanError('ROOT_BEHIND_MOUNT',root,'validate','owned root is excluded')
        fd=open_root(root)
        try:
            if not mounts.check(root,fresh=True):raise ScanError('ROOT_BEHIND_MOUNT',root,'validate','owned root became excluded')
            # Probe even an empty root: unsupported syscall must never pass.
            probe=fs_call('openat2-probe',root,lambda:open_child(fd,'.',O_PATH|os.O_NOFOLLOW|getattr(os,'O_CLOEXEC',0)))
            os.close(probe)
            mounts.refresh()
            st=fs_call('fstat',root,lambda:os.fstat(fd))
            per_root[root]=visit_dir(fd,root,st,st.st_dev)
        finally:os.close(fd)
    return {'status':'OK','allocated_bytes':total,'per_root_bytes':per_root,'inodes':count,'duplicate_inodes':duplicates,
            'excluded_mounts':[{'path':p,'fstypes':types} for p,types in sorted(mounts.skipped.items())],
            'vanished_entries':vanished_count,'vanished_entry_samples':vanished_samples,'entry_absence_rechecks':entry_rechecks,
            'kernel_excluded_mounts':sorted(kernel_excluded),'child_lookup_guard':'openat2-NO_XDEV-NO_SYMLINKS',
            'mountinfo_refreshes':mounts.refreshes,'mountinfo_changes':mounts.changes,'roots':roots}

def measure(roots,reader):
    try:return scan(roots,reader),0
    except ScanError as e:
        status='RETRY_MISSING' if isinstance(e,Missing) else 'ERROR'
        # Intentionally no partial allocated_bytes: caller must never use one.
        return {'status':status,'kind':e.kind,'path':e.path,'operation':e.operation,'errno':e.number,'error':e.message},75 if isinstance(e,Missing) else 1
    except Exception as e:
        return {'status':'ERROR','kind':'INTERNAL','error':repr(e)},1

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('roots',nargs='+');a=p.parse_args()
    try:
        with open('/proc/self/mountinfo',encoding='utf-8',errors='surrogateescape') as f:
            reader=PollMountReader(f)
            result,rc=measure(a.roots,reader)
            result['mountinfo_reads']=reader.reads
    except OSError as e:
        result,rc={'status':'ERROR','kind':'MOUNTINFO','operation':'open','errno':e.errno,'error':str(e)},1
    print(json.dumps(result,sort_keys=True));return rc

if __name__=='__main__':sys.exit(main())
