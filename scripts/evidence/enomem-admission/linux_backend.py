"""Linux-only pinned cgroup adapter and conservative all-process inventory.
No CLI, allocation, remote execution, service discovery or recursive deletion.
An admitted supervisor must create its own delegated cgroup before constructing
this adapter. Source-bound Linux qualification is recorded under results/soak; a new run still requires admission.
"""
import ctypes,os,re,signal,stat,struct,sys,time
from functools import lru_cache
from pathlib import Path
from containment import PinnedRoot,digest
from readiness import check

class LinuxCgroup:
 def __init__(self,path,nonce):
  check(sys.platform=='linux','Linux required')
  check(Path(path).name=='efs-diag-'+nonce+'.service','owner cgroup name')
  self.root=PinnedRoot(path);self.nonce=nonce;self.children={}
  try:
   # fstatfs writes a platform struct. An oversized aligned buffer safely holds it;
   # f_type is the first native long on Linux. cgroup2 magic from linux/magic.h.
   buf=(ctypes.c_long*64)();libc=ctypes.CDLL(None,use_errno=True)
   check(libc.fstatfs(self.root.fd,ctypes.byref(buf))==0 and buf[0]==0x63677270,'not cgroup v2')
   check(os.fstat(self.root.fd).st_uid==os.geteuid(),'cgroup not delegated to owner')
   check(not any(p.is_dir() for p in Path(path).iterdir()),'adopting existing children forbidden')
  except BaseException:self.root.close();raise
 def check_owner(self,nonce):
  check(nonce==self.nonce,'wrong nonce');self.root.verify()
 def _fd(self,name,flags):
  parts=name.split('/');check(len(parts)<=2 and all(re.fullmatch('[a-z0-9_.]+',p) and p not in ('.','..') for p in parts),'cgroup path')
  parent=self.root.fd;child=None
  try:
   if len(parts)==2:
    check(parts[0] in self.children,'unowned child cgroup')
    child=os.dup(self.children[parts[0]]);parent=child
    current=os.stat(parts[0],dir_fd=self.root.fd,follow_symlinks=False)
    pinned=os.fstat(child)
    check((current.st_dev,current.st_ino)==(pinned.st_dev,pinned.st_ino),'child cgroup replaced')
   return os.open(parts[-1],flags|os.O_NOFOLLOW,dir_fd=parent)
  finally:
   if child is not None:os.close(child)

 def read(self,name):
  fd=self._fd(name,os.O_RDONLY)
  try:
   data=os.read(fd,65537);check(len(data)<=65536,'cgroup record too large');return data.decode()
  finally:os.close(fd)
 def write(self,name,value):
  self.check_owner(self.nonce);fd=self._fd(name,os.O_WRONLY)
  try:
   data=(value+'\n').encode();check(os.write(fd,data)==len(data),'short cgroup write')
  finally:os.close(fd)
 def mkdir(self,name):
  self.check_owner(self.nonce);check(bool(re.fullmatch('[a-z0-9]+',name)),'child name')
  os.mkdir(name,0o700,dir_fd=self.root.fd)
  self.children[name]=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=self.root.fd)
 def attach_stopped(self,role,pid):
  # Only an unreaped, stopped direct child can be attached. PID remains reserved
  # until this single-threaded supervisor reaps it; no arbitrary PID adoption.
  fields=(Path('/proc')/str(pid)/'stat').read_text().rsplit(')',1)[1].split()
  check(fields[0]=='T' and int(fields[1])==os.getpid(),'child must be stopped and owned')
  self.write(role+'/cgroup.procs',str(pid))
  check(str(pid) in self.read(role+'/cgroup.procs').split(),'attachment missing')
 def close(self):
  for fd in self.children.values():os.close(fd)
  self.root.close()


def process_identity(proc,pid):
 text=(proc/str(pid)/'stat').read_text();fields=text.rsplit(')',1)[1].split()
 boot=(proc/'sys/kernel/random/boot_id').read_text().strip()
 check(bool(re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',boot)),'invalid boot identity')
 return {'pid':pid,'start_ticks':int(fields[19]),'pid_namespace':os.readlink(proc/str(pid)/'ns/pid'),'boot_id':boot}


def reference_identity(path,mount_devices=None):
 """O_PATH follows a procfs reference without opening payload data. Its local
 fdinfo names the actual mount, including detached mounts absent from mountinfo.
 """
 check(sys.platform=='linux' and hasattr(os,'O_PATH'),'Linux reference mount identity required')
 fd=os.open(path,os.O_PATH|os.O_CLOEXEC)
 try:
  with open('/proc/self/fdinfo/'+str(fd)) as stream:text=stream.read(65537)
  check(len(text)<=65536,'reference fdinfo bound')
  ids=[int(line.split(':',1)[1].strip()) for line in text.splitlines() if line.startswith('mnt_id:')]
  check(len(ids)==1,'reference mount identity missing')
  device=(mount_devices or {}).get(ids[0])
  if device is None:
   # Never ask a frozen FUSE daemon to service getattr. statx with no
   # attribute mask and DONT_SYNC reads kernel-cached device identity.
   buf=(ctypes.c_uint64*32)();libc=ctypes.CDLL(None,use_errno=True)
   if libc.statx(fd,b'',0x1000|0x4000,0,ctypes.byref(buf))!=0:
    code=ctypes.get_errno();raise OSError(code,os.strerror(code))
   major,minor=struct.unpack_from('=II',buf,0x88);device=f'{major}:{minor}'
  return {'mount_id':ids[0],'device':device,
          'target':os.readlink('/proc/self/fd/'+str(fd))}
 finally:os.close(fd)


def inventory(root,proc=Path('/proc'),clock=time.monotonic,expected_host=None,reference_reader=reference_identity,frozen_tasks=None):
 """No permission failure or disappearing process is interpreted as absence.
 Mountinfo is read for every mount namespace; refs for every PID/user. Stable
 before/after PID identities are required. A quiet host may still refuse.
 Root path aliases, hidden /proc tasks or unreadable namespaces remain blockers.
 """
 root=Path(root);rows=[];kernel_tasks=[];mounts=[];refs=[];ref_keys=set();errors=[];namespaces=set()
 deadline=clock()+5;descriptor_count=0;mount_bytes=0;map_bytes=0;mapping_count=0
 table_reuse={};task_sets={};task_records=[];map_records=[];group_mapping_records={};parsed_maps={};parsed_map_bytes=0
 views={};mount_ids={};mount_devices={};pending_refs=[];namespace_fds=set();host_proved=False;location=None
 from namespace_proof import mounts as parse_mounts,owner_location,project_aliases,refers_to_owner
 @lru_cache(maxsize=8192)
 def matches_owner(target,aliases):return refers_to_owner(target,aliases)
 def reference_key(row):return (row['pid'],row.get('tid',row['pid']),row['kind'],row['descriptor'])
 def append_reference(row):refs.append(row);ref_keys.add(reference_key(row))
 def within_bound():check(clock()<deadline,'inventory deadline')
 def pids():
  found=[]
  for p in proc.iterdir():
   within_bound()
   if p.name.isdigit():found.append(int(p.name))
   check(len(found)<=16384,'process inventory bound')
  return sorted(found)
 def tids(pid):
  found=[]
  for path in (proc/str(pid)/'task').iterdir():
   within_bound();check(path.name.isdigit(),'invalid task entry')
   found.append(int(path.name));check(len(found)<=16384,'task group bound')
  check(pid in found,'leader absent from task inventory')
  return sorted(found)
 def file_maps(base,count=False):
  nonlocal map_bytes,parsed_map_bytes
  with (base/'maps').open() as stream:text=stream.read(4*1024*1024+1)
  check(len(text)<=4*1024*1024,'task maps bound')
  if count:
   map_bytes+=len(text.encode());check(map_bytes<=64*1024*1024,'aggregate maps bound')
  if text in parsed_maps:return parsed_maps[text]
  parsed_map_bytes+=len(text.encode());check(parsed_map_bytes<=64*1024*1024,'parsed maps cache bound')
  records=[]
  for line in text.splitlines():
   within_bound();fields=line.split(maxsplit=5)
   check(len(fields)>=5 and re.fullmatch('[0-9a-f]+-[0-9a-f]+',fields[0]) and fields[4].isdigit(),'invalid maps record')
   # Anonymous heap/stack VMAs hold no file. Reading /proc allocates memory
   # in this observer too; only file-backed VMA records must stay identical.
   if int(fields[4]):records.append(line)
  result='\n'.join(records);parsed_maps[text]=result;return result
 def reference_row(pid,tid,path):
  kind=path.parent.name if path.parent.name in ('fd','map_files') else path.name
  row={'pid':pid,'kind':kind,'descriptor':int(path.name) if kind=='fd' else None}
  if tid!=pid:row['tid']=tid
  return row
 def inside(path):
  path=path.removesuffix(' (deleted)')
  return path==str(root) or path.startswith(str(root)+'/')
 def visible_proc(text):
  for line in text.splitlines():
   fields=line.split();check(len(fields)>=10 and '-' in fields,'invalid mountinfo')
   if fields[fields.index('-')+1]=='proc':
    check(not any(x.startswith('hidepid=') and x!='hidepid=0' for field in fields for x in field.split(',')),'hidden observer proc inventory')
 def unescape(s):return re.sub(r'\\([0-7]{3})',lambda m:chr(int(m[1],8)),s)
 try:
  before=pids()
  if expected_host is not None:
   check(type(expected_host) is dict and set(expected_host)=={'boot_id','pid_namespace'},'host identity fields')
   host=process_identity(proc,1)
   check(all(host[k]==v for k,v in expected_host.items()),'host boot/PID namespace mismatch')
   with (proc/'self/mountinfo').open() as f:observer_text=f.read(1024*1024+1)
   visible_proc(observer_text)
   observer_mounts=parse_mounts(observer_text)
   mount_devices.update({m['id']:m['device'] for m in observer_mounts})
   location=owner_location(root,observer_mounts);host_proved=True
  work=[]
  for pid in before:
   task_sets[pid]=tids(pid)
   work.extend((pid,tid,proc/str(pid)/'task'/str(tid)) for tid in task_sets[pid])
   check(len(work)<=262144,'aggregate task inventory bound')
  from frozen_files import FrozenTables,compare_files
  frozen_tasks=frozen_tasks or {}
  for tid,start in frozen_tasks.items():
   check((proc/str(tid)/'stat').read_text().rsplit(')',1)[1].split()[19]==start,'frozen task start changed')
  check(set(frozen_tasks)<={tid for _,tid,_ in work},'frozen task absent from inventory')
  def compare(left,right):within_bound();return compare_files(left,right)
  tables=FrozenTables({tid:pid for pid,tid,base in work},frozen_tasks,compare) if frozen_tasks else None
  table_reuse=tables.reuse.copy() if tables else {}
  descriptor_tables={};descriptor_names={}
  for pid,tid,base in work:
   try:
    within_bound()
    identity=process_identity(proc,pid)
    if tid==pid:rows.append(identity)
    status=(base/'stat').read_text().rsplit(')',1)[1].split()
    flags=int(status[6])
    if status[0]=='Z':
     # do_exit releases mm/files/fs/nsproxy before publishing EXIT_ZOMBIE.
     # A zombie group leader may still have live threads: never exempt those.
     check(task_sets[pid]==[pid] and tid==pid,'zombie has other threads')
     check(not list((base/'fd').iterdir()),'zombie retains descriptors')
     check((base/'stat').read_text().rsplit(')',1)[1].split()[0]=='Z' and
           identity==process_identity(proc,pid),'zombie identity changed')
     continue
    kernel_task=bool(flags & 0x00200000)
    if kernel_task and tid==pid:kernel_tasks.append(identity)
    ns=os.readlink(base/'ns/mnt')
    task_records.append((base,status[19],os.readlink(base/'ns/pid'),ns))
    if ns not in namespaces:
     namespaces.add(ns);check(len(namespaces)<=4096,'namespace inventory bound')
     with (base/'mountinfo').open() as stream:
      mount_text=stream.read(1024*1024+1)
     check(len(mount_text)<=1024*1024,'mountinfo bound')
     mount_bytes+=len(mount_text.encode());check(mount_bytes<=16*1024*1024,'aggregate mountinfo bound')
     aliases,held=project_aliases(*location,parse_mounts(mount_text)) if location else ([str(root)],[])
     views[ns]=(base/'mountinfo',mount_text,tuple(aliases))
     if location:
      parsed=parse_mounts(mount_text);mount_ids[ns]={m['id'] for m in parsed}
      mount_devices.update({m['id']:m['device'] for m in parsed})
     parsed_rows={m['id']:m for m in parse_mounts(mount_text)} if location else {}
     for mount_id in held:
      m=parsed_rows[mount_id]
      mounts.append({'namespace':ns,'mount_id':str(mount_id),'device':m['device'],'path':str(m['point'])})
     for line in mount_text.splitlines():
      within_bound()
      fields=line.split();check(len(fields)>=10 and '-' in fields,'invalid mountinfo')
      if host_proved:check(fields[fields.index('-')+1]!='nsfs','persistent namespace mount requires separate inventory')
      # root catches bind aliases; mountpoint catches private and FUSE mounts.
      if inside(unescape(fields[3])) or inside(unescape(fields[4])):mounts.append({'namespace':ns,'mount_id':fields[0],'device':fields[2],'path':unescape(fields[4])})
     if not host_proved:visible_proc(mount_text)
    def project_reference(target,reference,row):
     if re.fullmatch(r'mnt:\[\d+\]',target):namespace_fds.add(target)
     if host_proved and target.startswith('/'):pending_refs.append((row,reference))
     if matches_owner(target,views[ns][2]):append_reference(row)
    def observe(path):
     try:
      target=os.readlink(path);reference=None
      if host_proved and target.startswith('/'):
       reference=reference_reader(path,mount_devices) if reference_reader is reference_identity else reference_reader(path)
      project_reference(target,reference,reference_row(pid,tid,path))
      return target,reference
     except FileNotFoundError:
      if path.name not in ('exe','cwd') or not kernel_task or not (base/'stat').exists():raise
    for name in ('cwd','exe','root'):observe(base/name)
    per_process=0
    # Hold scandir open while observing entries. Closing an os.listdir-created
    # /proc/self/fd enumerator first would manufacture an ENOENT on its own fd.
    leader=tables.reuse.get(tid) if tables else None
    if leader is not None:
     check(leader in descriptor_tables,'shared table leader not observed')
     for name,cached in descriptor_tables[leader]:
      within_bound();descriptor_count+=1;per_process+=1
      check(per_process<=4096 and descriptor_count<=262144,'descriptor inventory bound')
      row={'pid':pid,'kind':'fd','descriptor':int(name)}
      if tid!=pid:row['tid']=tid
      project_reference(cached[0],cached[1],row)
    else:
     captured=[]
     with os.scandir(base/'fd') as descriptors:
      for entry in descriptors:
       within_bound();descriptor_count+=1;per_process+=1
       check(per_process<=4096 and descriptor_count<=262144,'descriptor inventory bound')
       captured.append((entry.name,observe(Path(entry.path))))
     if tables and tid in tables.reuse.values():
      descriptor_tables[tid]=captured;descriptor_names[tid]={name for name,_ in captured}
    # A file-backed mapping keeps an inode alive after close(fd). Require a
    # complete matching map_files view, and use the same mount/alias proof as
    # for descriptors. Permission failures or racing VMAs refuse the scan.
    map_base=proc/str(pid)
    maps_before=file_maps(base,count=True)
    # Linux exposes map_files only at the thread-group root. Tasks share
    # the mm; require their maps to match that view, never invent a TID path.
    if pid not in group_mapping_records:
     group_maps=file_maps(map_base)
     check(group_maps==maps_before,'task/group maps differ')
     file_ranges=set()
     for line in maps_before.splitlines():
      fields=line.split(maxsplit=5)
      file_ranges.add('-'.join(format(int(address,16),'x') for address in fields[0].split('-')))
     mapped=set()
     with os.scandir(map_base/'map_files') as entries:
      for entry in entries:
       within_bound();mapping_count+=1
       check(mapping_count<=262144 and re.fullmatch('[0-9a-f]+-[0-9a-f]+',entry.name),'mapping inventory bound/name')
       mapped.add(entry.name);observe(Path(entry.path))
     check(mapped==file_ranges,'incomplete map_files coverage: missing='+str(sorted(file_ranges-mapped))+' extra='+str(sorted(mapped-file_ranges)))
     group_mapping_records[pid]=(map_base,group_maps,mapped)
    else:
     _,group_maps,mapped=group_mapping_records[pid]
     check(group_maps==maps_before,'task/group maps differ')
    # map_files belongs to the group, so pin those references once. Every
    # task still supplies its own maps and namespace, checked again at end;
    # pending references are projected through all observed namespace aliases.
    check(file_maps(base)==maps_before,'mapping set changed')
    map_records.append((base,maps_before))
    check(identity==process_identity(proc,pid),'process replaced')
   except (OSError,ValueError,IndexError,KeyError) as error:errors.append({'pid':pid,'tid':tid,'error':type(error).__name__,'detail':str(error)})
  if host_proved:
   known_mounts={m['id'] for m in observer_mounts}.union(*mount_ids.values())
   aliases=set(project_aliases(*location,observer_mounts)[0])
   for _,_,view_aliases in views.values():aliases.update(view_aliases)
   aliases=tuple(sorted(aliases))
   for row,reference in pending_refs:
    within_bound()
    # Kernel pseudo-filesystems (e.g. memfd) and inherited /dev descriptors
    # cannot refer to owner data when their pinned device differs. A detached
    # reference on the owner filesystem remains an explicit proof failure.
    if reference['mount_id'] not in known_mounts:
     check(reference['device']!=location[0],'reference uses detached/unobserved owner mount')
    if matches_owner(reference['target'],aliases):
     if reference_key(row) not in ref_keys:append_reference(row)
  if tables:
   tables.verify()
   for tid,names in descriptor_names.items():
    check({p.name for p in (proc/str(tid)/'fd').iterdir()}==names,'frozen descriptor set changed')
  check(before==pids(),'process set changed')
  for pid,expected in task_sets.items():check(tids(pid)==expected,'task set changed')
  for base,start,pid_ns,mnt_ns in task_records:
   within_bound()
   check((base/'stat').read_text().rsplit(')',1)[1].split()[19]==start and
         os.readlink(base/'ns/pid')==pid_ns and os.readlink(base/'ns/mnt')==mnt_ns,'task identity/namespace changed')
  for base,text in map_records:
   within_bound()
   check(file_maps(base)==text,'final mapping set changed')
  for map_base,text,mapped in group_mapping_records.values():
   within_bound()
   check(file_maps(map_base)==text and {p.name for p in (map_base/'map_files').iterdir()}==mapped,'final mapping set changed')
  check(namespace_fds<=namespaces,'held mount namespace has no observable process')
  for path,text,_ in views.values():
   within_bound()
   with path.open() as f:after_text=f.read(1024*1024+1)
   check(after_text==text,'mount table changed during inventory')
  for identity in rows:
   within_bound();check(identity==process_identity(proc,identity['pid']),'final process identity changed')
 except (OSError,ValueError,IndexError,KeyError) as error:errors.append({'error':type(error).__name__,'detail':str(error)})
 return {'complete':not errors,'closure_proved':host_proved and not errors,'limitations':['host PID namespace/boot identity must be independently admitted','snapshot proof never authorizes deletion; external hardlinks forbidden by source/owner inventory'],'processes':rows,'frozen_descriptor_tables':table_reuse,'kernel_tasks':kernel_tasks,'namespace_count':len(namespaces),'mounts':mounts,'references':refs,'errors':errors,'digest':digest(rows)}

class OwnedChild:
 """Stopped-child attachment before exec; signals address only a pinned pidfd.
 Linux-only, single-threaded supervisor. Never accepts an existing process.
 Caller must bind the executable hash and complete argv/env in the fresh grant;
 dynamically linked runtime identity is a separate launch admission requirement.
 """
 def __init__(self,hierarchy,role,executable,expected_sha256,argv,env,cwd,log_fd,pass_fds=()):
  import hashlib,time
  check(sys.platform=='linux' and hasattr(os,'pidfd_open') and hasattr(signal,'pidfd_send_signal'),'Linux pidfds required')
  check(argv and argv[0]==str(executable),'explicit executable argv required')
  check(len(os.listdir('/proc/self/task'))==1,'spawn requires single-thread supervisor')
  self.pid=None;self.pidfd=None;self.status=None;self.identity=None
  check(all(type(x) is int and x>=3 for x in pass_fds),'invalid capture descriptor')
  fd=os.open(executable,os.O_RDONLY|os.O_NOFOLLOW)
  try:handshake_read,handshake_write=os.pipe()
  except BaseException:os.close(fd);raise
  try:
   st=os.fstat(fd);check(stat.S_ISREG(st.st_mode),'executable must be regular')
   h=hashlib.sha256();magic=os.read(fd,4);h.update(magic)
   check(magic==b'\x7fELF','execute pinned ELF interpreter/binary, not a script')
   for chunk in iter(lambda:os.read(fd,1024*1024),b''):h.update(chunk)
   check(h.hexdigest()==expected_sha256,'executable identity mismatch')
   os.lseek(fd,0,os.SEEK_SET)
   self.pid=os.fork()
   if self.pid==0:
    try:
     os.close(handshake_write)
     os.kill(os.getpid(),signal.SIGSTOP)
     start_digest=os.read(handshake_read,65).decode('ascii')
     if not re.fullmatch('[0-9a-f]{64}',start_digest):os._exit(125)
     os.close(handshake_read)
     child_env=dict(env,EFS_CAPTURE_PROCESS_START=start_digest)
     for inherited in pass_fds:os.set_inheritable(inherited,True)
     os.fchdir(cwd.fd);os.dup2(log_fd,1);os.dup2(log_fd,2)
     os.execve(fd,argv,child_env)
    except BaseException:os._exit(125)
   os.close(handshake_read);handshake_read=None
   self.pidfd=os.pidfd_open(self.pid)
   deadline=time.monotonic()+5
   while True:
    found,status=os.waitpid(self.pid,os.WUNTRACED|os.WNOHANG)
    if found:
     if not os.WIFSTOPPED(status):self.status=os.waitstatus_to_exitcode(status)
     check(os.WIFSTOPPED(status),'child exited before containment');break
    check(time.monotonic()<deadline,'child stop timeout');time.sleep(.01)
   hierarchy.attach_stopped(role,self.pid)
   self.identity=process_identity(Path('/proc'),self.pid)
   start_digest=digest(self.identity).encode('ascii')
   check(os.write(handshake_write,start_digest)==64,'short identity handshake')
   os.close(handshake_write);handshake_write=None
   signal.pidfd_send_signal(self.pidfd,signal.SIGCONT)
  except BaseException:
   if self.pid and self.pid>0 and self.status is None:
    # Unreaped direct child reserves its PID even if pidfd_open failed.
    try:os.kill(self.pid,signal.SIGKILL)
    except ProcessLookupError:pass
    try:os.waitpid(self.pid,0)
    except ChildProcessError:pass
   if self.pidfd is not None:os.close(self.pidfd);self.pidfd=None
   raise
  finally:
   os.close(fd)
   for pipe_fd in (handshake_read,handshake_write):
    if pipe_fd is not None:os.close(pipe_fd)
 def poll(self):
  if self.status is None:
   found,status=os.waitpid(self.pid,os.WNOHANG)
   if found:self.status=os.waitstatus_to_exitcode(status)
  return self.status
 def signal(self,sig):
  check(sig in (signal.SIGTERM,signal.SIGKILL),'unsupported stop signal')
  if self.poll() is None:
   try:signal.pidfd_send_signal(self.pidfd,sig)
   except ProcessLookupError:
    # Exit between poll and signal is normal. Do not hide a still-live failure.
    check(self.poll() is not None,'owned child signal failed while live')
 def close(self):
  check(self.poll() is not None,'cannot abandon live child')
  if self.pidfd is not None:os.close(self.pidfd);self.pidfd=None
