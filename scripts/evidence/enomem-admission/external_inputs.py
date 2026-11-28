"""Bounded observed-file manifests. No execution, admission or universal closure.

A trace is evidence only when its caller supplies independently established
initial-fd, process-root and observer provenance. Unsupported trace records
refuse; this module never upgrades partial capture to complete qualification.
"""
import ast,hashlib,json,os,re,stat,struct,time,sys
from pathlib import Path
from readiness import check

FIELDS=('st_dev','st_ino','st_mode','st_size','st_mtime_ns','st_ctime_ns','st_nlink')

def identity(path,clock=lambda:None):
    clock()
    path=Path(path);check(path.is_absolute(),'absolute external input required')
    # Record the spelling as well as target: a changed symlink is a mutation.
    links=[]
    for part in reversed((path,*path.parents)):
        clock()
        if part.is_symlink():
            st=part.lstat();links.append([str(part),os.readlink(part),*[getattr(st,k) for k in FIELDS]])
    resolved=path.resolve(strict=True)
    fd=os.open(resolved,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    try:
        before=os.fstat(fd);check(stat.S_ISREG(before.st_mode) and before.st_size<=1024**3,'external input type/size')
        digest=hashlib.sha256();total=0
        while True:
            clock();chunk=os.read(fd,1024*1024);clock()
            if not chunk:break
            total+=len(chunk);check(total<=1024**3,'external input grew');digest.update(chunk)
        after=os.fstat(fd)
        check(tuple(getattr(before,k) for k in FIELDS)==tuple(getattr(after,k) for k in FIELDS),'input changed while hashing')
        check(resolved.stat().st_ino==before.st_ino,'external input replaced')
        extra={}
        if sys.platform=='linux':
            import array,fcntl
            generation=array.array('l',[0]);fcntl.ioctl(fd,0x80087601,generation,True)
            fields=dict(line.split(':',1) for line in Path('/proc/self/fdinfo',str(fd)).read_text().splitlines())
            extra=dict(generation=generation[0]&0xffffffff,mount_id=int(fields['mnt_id']),filesystem_id=os.fstatvfs(fd).f_fsid)
        clock()
        return dict(**extra,device=[os.major(before.st_dev),os.minor(before.st_dev)],path=str(path),resolved=str(resolved),links=links,metadata=[getattr(before,k) for k in FIELDS],sha256=digest.hexdigest())
    finally:os.close(fd)

def freeze(paths):
    check(0<len(paths)<=65536,'external file count')
    deadline=time.monotonic()+120;rows={};total=0
    for path in sorted(set(map(str,paths))):
        check(time.monotonic()<deadline,'external identity deadline')
        row=identity(path);total+=row['metadata'][3];check(total<=8*1024**3,'external byte bound');rows[path]=row
    return rows

def verify(rows):
    check(freeze(rows)==rows,'external input replaced or mutated')

def interpreter(path):
    """Kernel-loaded ELF/shebang interpreter, absent from userspace open trace."""
    with open(path,'rb') as f:
        head=f.read(64)
        if head.startswith(b'#!'):
            f.seek(0);line=f.readline(4097);check(len(line)<=4096,'shebang bound')
            result=os.fsdecode(line[2:].strip().split()[0]);check(result.startswith('/'),'relative shebang');return result
        if head[:4]!=b'\x7fELF':return None
        check(head[4:6]==b'\x02\x01','unsupported ELF class/order')
        offset=struct.unpack_from('<Q',head,32)[0];size,count=struct.unpack_from('<HH',head,54)
        check(size==56 and count<=1024,'ELF program headers')
        for index in range(count):
            f.seek(offset+size*index);entry=f.read(size);check(len(entry)==size,'short ELF header')
            if struct.unpack_from('<I',entry)[0]==3:
                start=struct.unpack_from('<Q',entry,8)[0];length=struct.unpack_from('<Q',entry,32)[0]
                check(1<length<=4096,'ELF interpreter bound');f.seek(start);raw=f.read(length)
                check(raw.endswith(b'\0') and raw.startswith(b'/'),'ELF interpreter path');return os.fsdecode(raw[:-1])
    return None

# Only filesystem/process metadata, never read() buffer contents, is captured.
TRACE='%process,openat,openat2,mmap,dup,dup3,fcntl,recvmsg,recvmmsg,chdir,fchdir,chroot,pivot_root,setns,unshare,io_uring_setup,io_uring_enter,io_uring_register'

def parse_traces(files,roots,owned_roots,initial_fds_proved=False):
    """Validate strace -ff -yy -s65536 output; caller must prove root startup.

    File opens are conservatively counted even if never read. Absolute fd
    annotations cover mmap and SCM_RIGHTS inputs. Raw failed probes are retained
    in a separate observation list, not silently promoted to immutable inputs.
    """
    check(initial_fds_proved,'initial descriptor provenance missing')
    check(roots and set(roots)<=set(files),'missing execution root trace')
    check(len(files)<=16384,'trace process bound')
    inputs=set();executables=set();children=set();probes=[];total=0
    runtime=('/proc','/sys')
    def owned(path):return any(path==r or path.startswith(r+'/') for r in owned_roots)
    def record(path,execute=False):
        check(path.startswith('/') and '\\' not in path and '\n' not in path and '..' not in Path(path).parts,'unresolved trace path')
        if execute:executables.add(path)
        if owned(path):return
        if any(path==p or path.startswith(p+'/') for p in runtime):return
        if path in ('/dev/null','/dev/zero','/dev/urandom','/dev/random','/dev/fuse','/dev/tty'):return
        check(not path.endswith(' (deleted)'),'deleted external input')
        if execute:executables.add(path)
        inputs.add(path)
    for pid,path in files.items():
        raw=Path(path).read_bytes();total+=len(raw);check(total<=256*1024**2 and raw.endswith(b'\n'),'trace size/truncation')
        lines=raw.decode().splitlines();check(lines and re.fullmatch(r'\+\+\+ (?:exited with \d+|killed by SIG\w+(?: \(core dumped\))?) \+\+\+',lines[-1]),'trace lacks final exit')
        pending=None;seen_exec=False;first_call=True
        for line in lines:
            if line.startswith(('--- SIG','+++ ')):continue
            check('detached' not in line and not line.startswith('strace:'),'trace observer failure')
            if '<unfinished ...>' in line:
                check(pending is None,'overlapping trace syscall');pending=line.split('<unfinished ...>')[0];continue
            if line.startswith('<... '):
                check(pending is not None,'resumed syscall without start')
                line=pending+line.split(' resumed>',1)[1];pending=None
            match=re.match(r'(\w+)\((.*)\)\s+=\s+(.+)$',line)
            check(match is not None,'unparsed syscall record: '+line[:100])
            name,args,result=match.groups()
            if first_call and pid in roots:check(name in ('execve','execveat') and result=='0','root initial exec missing')
            first_call=False
            check(name not in ('io_uring_setup','io_uring_enter','io_uring_register','chroot','pivot_root','setns','unshare'),'unsupported IO/namespace transition')
            if name in ('clone','clone3'):check('CLONE_NEW' not in args and 'CLONE_UNTRACED' not in args,'unsupported clone namespace/tracing flags')
            if name in ('clone','clone3','fork','vfork') and re.match(r'^[1-9]\d*$',result):children.add(int(result))
            if name in ('execve','execveat') and result=='0':
                seen_exec=True
                m=re.search(r'"(?:[^"\\]|\\.)*"',args);check(m is not None,'exec path missing')
                spelling=ast.literal_eval(m[0])
                if spelling:record(spelling,True)
                else:
                    check(name=='execveat' and 'AT_EMPTY_PATH' in args,'empty exec path')
                    targets=re.findall(r'\d+<(/[^>]+)>',args);check(targets,'exec fd unresolved')
                    for target in targets:record(target,True)
            if result.startswith('-1 '):probes.append(dict(pid=pid,call=line));continue
            if name in ('open','openat','openat2'):
                m=re.match(r'\d+<(/[^>]+)>',result);check(m is not None,'open fd path missing')
                # Directory handles and write-only output are not regular input.
                if 'O_DIRECTORY' not in args and 'O_WRONLY' not in args and 'O_PATH' not in args:record(m[1])
            elif name in ('mmap','recvmsg','recvmmsg'):
                check('...' not in args and 'MSG_CTRUNC' not in args and 'MSG_TRUNC' not in args,'truncated mapping/descriptor record')
                if name in ('recvmsg','recvmmsg') and 'SCM_RIGHTS' in args:
                    blocks=re.findall(r'cmsg_type=SCM_RIGHTS, cmsg_data=\[([^]]*)\]',args)
                    check(blocks,'unparsed transferred descriptors')
                    for block in blocks:
                        check(re.fullmatch(r'\d+<(/[^>]+)>(?:, \d+<(/[^>]+)>)*',block) is not None,'unresolved transferred descriptor')
                for target in re.findall(r'\d+<(/[^>]+)>',args):record(target)
                if name=='mmap' and 'MAP_ANONYMOUS' not in args:
                    check(re.search(r'\d+<[^>]+>',args),'mapping fd unresolved')
            elif name not in ('execve','execveat','clone','clone3','fork','vfork','exit','exit_group','munmap','dup','dup2','dup3','fcntl','close','chdir','fchdir'):
                # %file includes metadata probes; these remain observations.
                probes.append(dict(pid=pid,call=line))
        check(pending is None,'unfinished syscall at trace end')
        if pid in roots:check(seen_exec,'root initial exec missing')
    check(children<=set(files),'missing descendant trace')
    check(set(files)<=set(roots)|children,'unproven trace process ancestry')
    return dict(paths=sorted(inputs),executables=sorted(executables),probes=probes,processes=sorted(files))


def accept(manifest,observation):
    missing=set(observation['paths'])-set(manifest)
    check(not missing,'new observed external inputs: '+str(sorted(missing)[:10]))
    verify(manifest)
    return {'verdict':'PASS','scope':'observed regular-file inputs only','files':len(manifest)}


def inode_catalog(root='/',exclude=()):
    """Prelaunch root-filesystem identity census, without reading file payloads.

    This is not a hash manifest and never admits an input. It prevents an old
    external inode linked into the owner tree from being called newly generated.
    Other filesystems remain unresolved until independently inventoried.
    """
    check(sys.platform=='linux','Linux inode catalog required')
    import fcntl,array
    root=Path(root);device=root.stat().st_dev;rows={};deadline=time.monotonic()+120;count=0
    skipped=[]
    def refuse_walk(error):raise error
    for directory,dirs,files in os.walk(root,followlinks=False,onerror=refuse_walk):
        check(time.monotonic()<deadline,'inode census deadline')
        kept=[]
        for name in dirs:
            p=Path(directory)/name
            if any(str(p)==x or str(p).startswith(x+'/') for x in exclude):continue
            st=p.lstat()
            if stat.S_ISLNK(st.st_mode):skipped.append(dict(path=str(p),reason='symlink'));continue
            if st.st_dev==device:kept.append(name)
            else:skipped.append(dict(path=str(p),reason='other filesystem',device=[os.major(st.st_dev),os.minor(st.st_dev)]))
        dirs[:]=kept
        for name in files:
            p=Path(directory)/name;st=p.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_dev!=device:continue
            count+=1;check(count<=200000,'inode census file bound')
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
            try:
                current=os.fstat(fd);check((current.st_dev,current.st_ino)==(st.st_dev,st.st_ino),'census replacement')
                version=array.array('l',[0]);fcntl.ioctl(fd,0x80087601,version,True)
                key=f'{os.major(st.st_dev)}:{os.minor(st.st_dev)}:{st.st_ino}:{version[0]&0xffffffff}'
                rows.setdefault(key,[]).append(str(p))
            finally:os.close(fd)
    return dict(files=rows,complete=True,root=str(root),device=[os.major(device),os.minor(device)],excluded=list(exclude),skipped=skipped,regular_files=count)
