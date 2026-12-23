#!/usr/bin/env python3
"""Bounded root-orchestrated multi-UID tests on one owned allow_other mount.
Never creates accounts or changes host permission/FUSE settings. The mount must
be nosuid,nodev: set-ID tests verify suppression, not privilege elevation.
Usage: posix_identity.py MOUNT HELPER_ELF --results FILE --tag UNIQUE
"""
import argparse,ctypes,errno,json,os,pathlib,shutil,signal,stat,subprocess,sys,time
A=65534;B=65533;C=65532
CHILD=r'''
import ctypes,os,sys,json
op,p,*args=sys.argv[1:]
caps={k:v.strip() for k,v in (line.split(':',1) for line in open('/proc/self/status') if line.startswith('Cap'))}
r={'uids':os.getresuid(),'gids':os.getresgid(),'groups':os.getgroups(),'caps':caps,
   'uid':os.getuid(),'euid':os.geteuid(),'gid':os.getgid(),'op':op,'path':p,'args':args}
try:
 if op=='create':
  with open(p,'xb') as f:f.write(b'identity fixture')
 elif op=='read':
  with open(p,'rb') as f:r['text']=f.read().decode()
 elif op=='write':
  with open(p,'ab') as f:f.write(b'changed')
 elif op=='zero_write':
  fd=os.open(p,os.O_WRONLY|os.O_APPEND)
  try:r['written']=os.write(fd,b'')
  finally:os.close(fd)
 elif op=='listdir':r['names']=os.listdir(p)
 elif op=='chdir':os.chdir(p)
 elif op in ('access','eaccess'):
  libc=ctypes.CDLL(None,use_errno=True)
  if libc.faccessat(-100,os.fsencode(p),int(args[0]),0x200 if op=='eaccess' else 0):raise OSError(ctypes.get_errno(),op,p)
 elif op=='unlink':os.unlink(p)
 elif op=='rmdir':os.rmdir(p)
 elif op=='truncate':os.truncate(p,0)
 elif op=='ftruncate':
  fd=os.open(p,os.O_WRONLY)
  try:os.ftruncate(fd,0)
  finally:os.close(fd)
 elif op=='fchmod':
  fd=os.open(p,os.O_RDONLY)
  try:os.fchmod(fd,int(args[0],8))
  finally:os.close(fd)
 elif op=='rename':os.rename(p,args[0])
 elif op=='link':os.link(p,args[0])
 elif op=='symlink':os.symlink(args[0],p)
 elif op=='chmod':os.chmod(p,int(args[0],8))
 elif op=='chown':os.chown(p,int(args[0]),int(args[1]))
 elif op=='utime':os.utime(p,ns=(int(args[0]),int(args[1])))
 elif op in ('utimensat', 'utimensat_null', 'futimens', 'futimens_null'):
  # Linux 64-bit time_t ABI, including UTIME_NOW and UTIME_OMIT.
  assert ctypes.sizeof(ctypes.c_long)==8
  class Timespec(ctypes.Structure):
   _fields_=[('sec',ctypes.c_long),('nsec',ctypes.c_long)]
  ts=None if op.endswith('_null') else (Timespec*2)(Timespec(0,int(args[0])),Timespec(0,int(args[1])))
  libc=ctypes.CDLL(None,use_errno=True)
  if op.startswith('futimens'):
   call=libc.futimens
   call.argtypes=[ctypes.c_int,ctypes.POINTER(Timespec)]
   fd=os.open(p,os.O_RDONLY)
   try:
    rc=call(fd,ts)
    error=ctypes.get_errno()
   finally:os.close(fd)
  else:
   call=libc.utimensat
   call.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.POINTER(Timespec),ctypes.c_int]
   rc=call(-100,os.fsencode(p),ts,0)
   error=ctypes.get_errno()
  if rc:raise OSError(error,os.strerror(error),p)
 elif op=='mkdir':os.mkdir(p,0o777)
 elif op=='exec':
  import subprocess
  x=subprocess.run([p],capture_output=True,text=True,timeout=8)
  r.update(exit=x.returncode,stdout=x.stdout)
 else:raise ValueError(op)
 r['errno']=0
except OSError as e:r.update(errno=e.errno,error=str(e))
print(json.dumps(r))
'''
class NotRun(Exception):pass

CAP_BITS={'chown':0,'dac_override':1,'dac_read_search':2,'fowner':3,'fsetid':4}
def actor(uid,op,path,*args,gid=None,groups=(),caps=(),userns=False,without=(),ns_users=None,ns_groups=None):
    """caps: ambient capabilities the non-root actor keeps (K450). userns: run it as root
    of its own unprivileged user namespace, with every capability there.
    without: uid 0 with these capabilities dropped. ns_users/ns_groups (caller is root): run it as the root
    of a user namespace whose ids 0, 1, ... are these, in order."""
    gid=uid if gid is None else gid
    def drop():os.setgroups(list(groups));os.setgid(gid);os.setuid(uid)
    cmd=[sys.executable,'-c',CHILD,op,str(path),*[str(x) for x in args]]
    if caps:
        drop=None;names=','.join('+'+c for c in caps)
        cmd=['setpriv','--reuid',str(uid),'--regid',str(gid),'--clear-groups',
             '--inh-caps',names,'--ambient-caps',names,*cmd]
    if userns:cmd=['unshare','--user','--map-root-user',*cmd]
    if without:
        drop=None;names=','.join('-'+c for c in without)
        cmd=['setpriv','--bounding-set',names,'--inh-caps',names,*cmd]
    if ns_users:
        drop=None
        maps=[f'--map-users={i}:{u}:1' for i,u in enumerate(ns_users)]+[f'--map-groups={i}:{g}:1' for i,g in enumerate(ns_groups or ns_users)]
        cmd=['unshare','--user',*maps,'--setuid','0','--setgid','0',*cmd]
    p=subprocess.run(cmd,preexec_fn=drop,capture_output=True,text=True,timeout=10)
    assert p.returncode==0,p.stderr
    r=json.loads(p.stdout)
    if os.environ.get('EFS_POSIX_ACTOR_TRACE')=='1': print(p.stdout.strip(),flush=True)
    if without:
        assert r.get('uids')==[0]*3 and not any(int(r['caps']['CapEff'],16)>>CAP_BITS[c]&1 for c in without),r
        return r
    if ns_users:
        assert r.get('uids')==[0]*3,r
        return r
    if userns:
        assert r.get('uids')==[0]*3 and int(r['caps']['CapEff'],16)>>CAP_BITS['fowner']&1,r
        return r
    assert r.get('uids')==[uid]*3 and r.get('gids')==[gid]*3 and sorted(r['groups'])==sorted(groups),r
    if uid: assert all(int(r['caps'][k],16)==sum(1<<CAP_BITS[c] for c in caps) for k in ('CapEff','CapPrm','CapAmb')),r
    return r

def ok(r):assert r['errno']==0,r;return r

def denied(r,*errors):assert r['errno'] in (errors or (errno.EACCES,errno.EPERM)),r

def owned(p,uid,mode=0o644):
    p.write_bytes(b'identity fixture');os.chown(p,uid,uid);os.chmod(p,mode);return p

def acl(path,text,default=False):
    lib=ctypes.CDLL('libacl.so.1',use_errno=True)
    lib.acl_from_text.argtypes=[ctypes.c_char_p];lib.acl_from_text.restype=ctypes.c_void_p
    lib.acl_set_file.argtypes=[ctypes.c_char_p,ctypes.c_int,ctypes.c_void_p];lib.acl_set_file.restype=ctypes.c_int
    lib.acl_free.argtypes=[ctypes.c_void_p]
    a=lib.acl_from_text(text.encode());assert a,'bad ACL fixture'
    try:
        if lib.acl_set_file(os.fsencode(path),0x4000 if default else 0x8000,a):
            e=ctypes.get_errno()
            if e in (errno.ENOTSUP,errno.EOPNOTSUPP,errno.ENOSYS):raise NotRun('POSIX ACL unsupported errno='+str(e))
            raise OSError(e,os.strerror(e))
    finally:lib.acl_free(a)

CASES=[]
def case(fn):CASES.append(fn);return fn

@case
def sticky_foreign_unlink_denied(d,h):
    os.chmod(d,0o1777);v=owned(d/'victim',A)
    ok(actor(B,'create',d/'own'));denied(actor(B,'unlink',v));assert v.exists()
    ok(actor(A,'unlink',v));ok(actor(B,'unlink',d/'own'))

@case
def sticky_foreign_rename_denied(d,h):
    os.chmod(d,0o1777);v=owned(d/'victim',A)
    ok(actor(B,'create',d/'own'));denied(actor(B,'rename',v,d/'stolen'));assert v.exists() and not (d/'stolen').exists()
    denied(actor(B,'rename',d/'own',v));assert (d/'own').exists() and v.read_bytes()==b'identity fixture'
    ok(actor(A,'rename',v,d/'renamed'));assert not v.exists()

@case
def sticky_directory_owner_can_remove_foreign(d,h):
    os.chown(d,B,B);os.chmod(d,0o1777);v=owned(d/'victim',A)
    ok(actor(B,'unlink',v));assert not v.exists()

@case
def nonsticky_parent_allows_foreign_unlink(d,h):
    os.chmod(d,0o777);v=owned(d/'victim',A,0o000)
    ok(actor(B,'unlink',v));assert not v.exists()

@case
def foreign_chmod_denied(d,h):
    os.chmod(d,0o777);v=owned(d/'victim',A,0o644)
    ok(actor(B,'read',v));denied(actor(B,'chmod',v,'777'));assert stat.S_IMODE(v.stat().st_mode)==0o644
    ok(actor(A,'chmod',v,'600'))

@case
def sticky_foreign_rename_replacement_denied(d,h):
    os.chmod(d,0o1777);v=owned(d/'victim',A);own=owned(d/'own',B)
    denied(actor(B,'rename',own,v));assert own.exists() and v.read_bytes()==b'identity fixture'
    ok(actor(A,'rename',v,d/'renamed'))

@case
def sticky_foreign_rmdir_denied(d,h):
    os.chmod(d,0o1777);v=d/'victim';v.mkdir();os.chown(v,A,A)
    denied(actor(B,'rmdir',v));assert v.is_dir();ok(actor(A,'rmdir',v))

@case
def sticky_root_can_remove_foreign(d,h):
    os.chmod(d,0o1777);v=owned(d/'victim',A);v.unlink();assert not v.exists()

@case
def foreign_fchmod_denied(d,h):
    os.chmod(d,0o755);v=owned(d/'victim',A,0o644)
    denied(actor(B,'fchmod',v,'777'));assert stat.S_IMODE(v.stat().st_mode)==0o644
    ok(actor(A,'fchmod',v,'600'))

@case
def setid_cleared_on_owner_truncate(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o6755)
    ok(actor(A,'truncate',p));assert not p.stat().st_mode&(stat.S_ISUID|stat.S_ISGID)

@case
def setid_cleared_on_foreign_truncate(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o6777)
    ok(actor(B,'truncate',p));assert p.stat().st_size==0 and not p.stat().st_mode&(stat.S_ISUID|stat.S_ISGID)

@case
def setid_cleared_on_foreign_ftruncate(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o6777)
    ok(actor(B,'ftruncate',p));assert p.stat().st_size==0 and not p.stat().st_mode&(stat.S_ISUID|stat.S_ISGID)

@case
def failed_foreign_truncate_preserves_setid(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o4755)
    denied(actor(B,'truncate',p));assert stat.S_IMODE(p.stat().st_mode)==0o4755

@case
def setgid_cleared_on_owner_write(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o2755)
    ok(actor(A,'write',p));assert not p.stat().st_mode&stat.S_ISGID

@case
def setid_cleared_on_foreign_authorized_write(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o6777)
    ok(actor(B,'write',p));assert not p.stat().st_mode&(stat.S_ISUID|stat.S_ISGID)

@case
def nonexecutable_sgid_preserved_on_owner_write(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o2644)
    ok(actor(A,'write',p));assert p.stat().st_mode&stat.S_ISGID

@case
def zero_write_preserves_setid(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o6755)
    assert ok(actor(A,'zero_write',p))['written']==0
    assert stat.S_IMODE(p.stat().st_mode)==0o6755

@case
def privileged_root_write_preserves_setid(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o6755)
    ok(actor(0,'write',p));assert stat.S_IMODE(p.stat().st_mode)==0o6755

@case
def failed_write_preserves_setid(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o6755)
    denied(actor(B,'write',p));assert stat.S_IMODE(p.stat().st_mode)==0o6755

@case
def primary_group_permission_matrix(d,h):
    os.chmod(d,0o755);v=owned(d/'victim',A,0o640)
    ok(actor(B,'read',v,gid=A));denied(actor(B,'write',v,gid=A));denied(actor(C,'read',v))

@case
def supplementary_group_permission_matrix(d,h):
    os.chmod(d,0o755);v=owned(d/'victim',A,0o640)
    ok(actor(B,'read',v,groups=(A,)));denied(actor(B,'write',v,groups=(A,)));denied(actor(B,'read',v))

@case
def setgid_foreign_group_inheritance(d,h):
    os.chown(d,A,A);os.chmod(d,0o2777)
    ok(actor(B,'mkdir',d/'child'));s=(d/'child').stat();assert s.st_gid==A and s.st_mode&stat.S_ISGID,s
    ok(actor(B,'create',d/'file'));s=(d/'file').stat();assert s.st_gid==A and not s.st_mode&stat.S_ISGID,s

def executable(d,h,uid=0,mode=0o755,gid=None):
    p=d/'probe';shutil.copyfile(h,p);os.chown(p,uid,uid if gid is None else gid);os.chmod(p,mode);return p

@case
def native_exec_without_x_denied(d,h):
    os.chmod(d,0o755);p=executable(d,h,mode=0o644);denied(actor(B,'exec',p),errno.EACCES)
    os.chmod(p,0o755);r=ok(actor(B,'exec',p));assert r['exit']==0 and list(map(int,r['stdout'].split()))==[B,B,B,B],r

@case
def native_exec_x_only_and_owner_precedence(d,h):
    os.chmod(d,0o755);p=executable(d,h,uid=A,mode=0o111)
    denied(actor(B,'read',p));assert ok(actor(B,'exec',p))['exit']==0
    os.chmod(p,0o611);denied(actor(A,'exec',p),errno.EACCES);assert ok(actor(B,'exec',p))['exit']==0

@case
def nosuid_prevents_setuid_setgid_transition(d,h):
    os.chmod(d,0o755);p=executable(d,h,uid=0,mode=0o6755,gid=A)
    r=ok(actor(B,'exec',p));assert r['exit']==0 and list(map(int,r['stdout'].split()))==[B,B,B,B],r

@case
def setuid_cleared_on_owner_write(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o4755)
    ok(actor(A,'write',p));assert not p.stat().st_mode&stat.S_ISUID,oct(p.stat().st_mode)

@case
def setid_cleared_on_chown(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o6755)
    os.chown(p,B,B);assert not p.stat().st_mode&(stat.S_ISUID|stat.S_ISGID),oct(p.stat().st_mode)

@case
def acl_named_user_access_and_mask(d,h):
    os.chmod(d,0o755);p=owned(d/'victim',A,0o600);denied(actor(B,'read',p))
    acl(p,'u::rw-,u:%d:rw-,g::---,m::rw-,o::---'%B)
    ok(actor(B,'read',p));ok(actor(B,'write',p));denied(actor(C,'read',p))
    acl(p,'u::rw-,u:%d:rw-,g::---,m::r--,o::---'%B)
    ok(actor(B,'read',p));denied(actor(B,'write',p))

@case
def default_acl_inheritance(d,h):
    os.chown(d,A,A);os.chmod(d,0o777)
    acl(d,'u::rwx,u:%d:rwx,g::---,m::rwx,o::---'%B)
    acl(d,'u::rwx,u:%d:rwx,g::---,m::rwx,o::---'%B,default=True)
    ok(actor(A,'create',d/'child'));ok(actor(B,'read',d/'child'));ok(actor(B,'write',d/'child'));denied(actor(C,'read',d/'child'))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('mount');p.add_argument('helper');p.add_argument('--results',required=True);p.add_argument('--tag',required=True);a=p.parse_args()
    assert os.geteuid()==0,'requires isolated root orchestrator'
    root=pathlib.Path(a.mount).resolve();helper=pathlib.Path(a.helper).resolve();assert helper.is_file()
    mounts=[x.split() for x in pathlib.Path('/proc/mounts').read_text().splitlines()]
    options=next((x[3].split(',') for x in mounts if x[1]==str(root)),None)
    assert options and 'nosuid' in options and 'nodev' in options,'requires nosuid,nodev test mount'
    base=root/('posix-identities-'+a.tag);base.mkdir();os.chmod(base,0o777)
    # Positive probes prevent FUSE mount-owner or ancestor-path denial from
    # masquerading as sticky/access enforcement. No new accounts are created.
    for uid in (A,B,C):ok(actor(uid,'create',base/('probe-'+str(uid))))
    def deadline(signum,frame):raise TimeoutError('identity case exceeded 15s')
    signal.signal(signal.SIGALRM,deadline)
    rows=[];started=time.time()
    for fn in CASES:
        d=base/fn.__name__;d.mkdir();before=time.monotonic()
        signal.alarm(15)
        try:fn(d,helper);status='PASS';detail=''
        except NotRun as e:status='NOTRUN';detail=str(e)
        except BaseException as e:status='FAIL';detail=type(e).__name__+': '+str(e)
        finally:signal.alarm(0)
        if status=='PASS':shutil.rmtree(d)
        rows.append({'case':fn.__name__,'result':status,'detail':detail,'seconds':time.monotonic()-before})
        print(status,fn.__name__,detail,flush=True)
        tmp=pathlib.Path(a.results+'.tmp');tmp.write_text(json.dumps({'started':started,'rows':rows,'selected':len(CASES),'complete':len(rows)==len(CASES),'fixture':str(base),'mount_options':options},indent=2));os.replace(tmp,a.results)
    if all(x['result']=='PASS' for x in rows):shutil.rmtree(base)
    return 1 if any(x['result']=='FAIL' for x in rows) else 0
if __name__=='__main__':raise SystemExit(main())
