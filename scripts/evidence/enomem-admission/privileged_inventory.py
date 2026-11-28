"""Fixed-root procfs broker. No command execution or deletion API.
Freezes only the nonce-bound fixture cgroup during each process snapshot.

The admitted root parent creates the socket, fixes the owner inode/nonce/UID and
services requests. Clients authenticate root using Linux SO_PEERCRED. The parent
must keep its executable and socket directory outside the fixture UID's control.
"""
import contextlib,json,os,socket,stat,struct,time,signal
from pathlib import Path
from containment import PinnedRoot
from linux_backend import inventory,process_identity
from readiness import check,Refused

MAX_REPLY=8*1024*1024

@contextlib.contextmanager
def capture_deadline(deadline):
    # Root broker runs on its main thread. Interrupt a stalled local file read;
    # chunk checks alone cannot bound a blocking read/open/stat operation.
    check(signal.getitimer(signal.ITIMER_REAL)==(0.0,0.0),'capture timer already active')
    remaining=deadline-time.monotonic()
    check(remaining>0,'broker snapshot deadline')
    def expired(signum,frame):raise Refused('broker snapshot deadline')
    previous=signal.signal(signal.SIGALRM,expired)
    try:
        signal.setitimer(signal.ITIMER_REAL,remaining)
        yield
        check(time.monotonic()<deadline,'broker snapshot deadline')
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,previous)


def receive(connection,limit):
    data=bytearray()
    while True:
        chunk=connection.recv(min(65536,limit+1-len(data)))
        if not chunk:break
        data.extend(chunk);check(len(data)<=limit,'inventory protocol bound')
    return json.loads(data)


def credentials(connection):
    return struct.unpack('3i',connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))


def request(endpoint,nonce,root_identity,host_identity):
    path=Path(endpoint)
    info=path.stat(follow_symlinks=False)
    check(stat.S_ISSOCK(info.st_mode) and info.st_uid==0,'inventory endpoint is not root-owned socket')
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(20);connection.connect(str(path))
        check(credentials(connection)[1]==0,'inventory server is not root')
        connection.sendall(json.dumps({'nonce':nonce,'root_identity':list(root_identity)}).encode())
        connection.shutdown(socket.SHUT_WR)
        reply=receive(connection,MAX_REPLY)
    check(reply.get('nonce')==nonce and reply.get('root_identity')==list(root_identity) and
          reply.get('host_identity')==host_identity,'inventory reply identity')
    check(reply.get('error') is None,'privileged inventory: '+str(reply.get('error')))
    return reply['observation'],reply['cgroups'],reply['allocation']


class Broker:
    def __init__(self,endpoint,root,nonce,uid,host_identity,infrastructure=(),allocated=None,diagnostics=False):
        check(os.geteuid()==0 and uid>0,'separate privileged observer required')
        self.diagnostics=diagnostics;self.resource_samples=[];self.workload_samples=0;self.scan_profile=[]
        self.endpoint=Path(endpoint);self.root=Path(root);self.nonce=nonce;self.uid=uid;self.host=host_identity;self.infrastructure=tuple(infrastructure);self.scan_retries=[];self.scan_timings=[];self.producer_observations={};self.allocated=allocated
        parent=self.endpoint.parent.stat(follow_symlinks=False)
        check(parent.st_uid==0 and not parent.st_mode&0o022,'root-controlled socket directory required')
        with PinnedRoot(root) as pinned:self.identity=list(pinned.identity)
        self.socket=socket.socket(socket.AF_UNIX);self.socket.bind(str(endpoint))
        os.chmod(endpoint,0o666);self.socket.listen(1)
    @contextlib.contextmanager
    def frozen(self,pid):
        prefix=f'/user.slice/user-{self.uid}.slice/user@{self.uid}.service/app.slice/efs-diag-{self.nonce}.service'
        membership=Path('/proc',str(pid),'cgroup').read_text().strip()
        check(membership in ('0::'+prefix,'0::'+prefix+'/supervisor'),'inventory peer outside admitted cgroup')
        with PinnedRoot(Path('/sys/fs/cgroup')/prefix.lstrip('/')) as parent,contextlib.ExitStack() as stack:
            check(os.fstat(parent.fd).st_uid==self.uid,'fixture cgroup owner mismatch')
            roles=set(os.listdir(parent.fd)) & {'supervisor','build','workload','client1','client2','node1','node2','node3'}
            phases=[['build','workload'],['client1','client2'],['node1','node2','node3'],['supervisor']] if roles else [[None]]
            frozen=[];frozen_groups=[];deadline=time.monotonic()+8
            try:
                # Let the servers complete calls from each layer before freezing
                # that layer. Freezing FUSE callers and servers simultaneously
                # can leave a caller stuck in an uninterruptible kernel wait.
                for phase in phases:
                    current=[]
                    for role in phase:
                        if role is not None and role not in roles:continue
                        group=parent if role is None else stack.enter_context(PinnedRoot(Path('/sys/fs/cgroup')/prefix.lstrip('/')/role))
                        check(os.fstat(group.fd).st_uid==self.uid,'fixture role owner mismatch')
                        fd=os.open('cgroup.freeze',os.O_WRONLY|os.O_NOFOLLOW,dir_fd=group.fd)
                        frozen.append(fd);frozen_groups.append(group);check(os.write(fd,b'1')==1,'cgroup freeze write');current.append(group)
                    for group in current:
                        while True:
                            events=os.open('cgroup.events',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=group.fd)
                            try:values=dict(line.split() for line in os.read(events,4096).decode().splitlines())
                            finally:os.close(events)
                            if values.get('frozen')=='1':break
                            check(time.monotonic()<deadline,'fixture freeze timeout');time.sleep(.01)
                def frozen_tasks():
                    tasks={}
                    for group in frozen_groups:
                        fd=os.open('cgroup.threads',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=group.fd)
                        try:raw=os.read(fd,1024*1024+1)
                        finally:os.close(fd)
                        check(len(raw)<=1024*1024,'frozen thread bound')
                        for tid in map(int,raw.split()):tasks[tid]=Path('/proc',str(tid),'stat').read_text().rsplit(')',1)[1].split()[19]
                        fd=os.open('cgroup.events',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=group.fd)
                        try:events=dict(line.split() for line in os.read(fd,4096).decode().splitlines())
                        finally:os.close(fd)
                        check(events.get('frozen')=='1','pinned fixture group thawed during inventory')
                    return tasks
                self.frozen_tasks=frozen_tasks()
                yield
                check(self.frozen_tasks==frozen_tasks(),'frozen task membership changed')
            finally:
                self.frozen_tasks={}

                errors=[]
                for fd in reversed(frozen):
                    try:
                        os.lseek(fd,0,os.SEEK_SET);check(os.write(fd,b'0')==1,'cgroup thaw write')
                    except BaseException as error:errors.append(str(error))
                    finally:os.close(fd)
                check(not errors,'fixture thaw failures: '+str(errors))
    def observe_producers(self,row,groups,clock):
        from external_inputs import identity as file_identity
        prefix=f'/user.slice/user-{self.uid}.slice/user@{self.uid}.service/app.slice/efs-diag-{self.nonce}.service/'
        processes={p['pid']:p for p in row['processes']}
        for role,observed in self.producer_observations.items():
            clock();pid=observed['process']['pid']
            check(processes.get(pid)==observed['process'] and
                  groups.get(str(pid),'').removeprefix('0::')==observed['cgroup'],
                  'producer process replaced')
        for process in row['processes']:
            clock()
            group=groups[str(process['pid'])].removeprefix('0::')
            if not group.startswith(prefix):continue
            role=group[len(prefix):]
            if role not in ('node1','node2','node3','client1','client2'):continue
            # Helpers inherit the producer's cgroup. The recorded leader was
            # checked above; descendants retain the normal global scan checks.
            if role in self.producer_observations:continue
            executable=self.root/'build'/('efsd' if role.startswith('node') else 'efs-fuse')
            if os.readlink('/proc/'+str(process['pid'])+'/exe')!=str(executable):continue
            actual=file_identity(executable,clock=clock)
            build=json.loads((self.root/'evidence/build-identity.json').read_text())
            check(actual['sha256']==build['binaries'][executable.name],'producer build executable changed')
            check(process==process_identity(Path('/proc'),process['pid']),'producer changed during root capture')
            self.producer_observations[role]=dict(process=process,executable=actual,build=build,cgroup=group)
            (self.endpoint.parent/'producer-observations.json').write_text(json.dumps(self.producer_observations))

    def snapshot(self,clock):
        # Process and cgroup membership form one snapshot. A process can exit
        # after inventory() finishes; retry the whole pair within the same bound.
        for attempt in range(3):
            row=inventory(self.root,expected_host=self.host,clock=clock,frozen_tasks=getattr(self,'frozen_tasks',None))
            if not row['complete']:
                self.scan_retries.append(row['errors']);continue
            groups={}
            try:
                for identity in row['processes']:
                    clock()
                    process=identity['pid']
                    groups[str(process)]=Path('/proc',str(process),'cgroup').read_text().strip()
                    check(identity==process_identity(Path('/proc'),process),'process changed during cgroup read')
                return row,groups
            except (FileNotFoundError,ProcessLookupError,Refused) as error:
                self.scan_retries.append([dict(error=type(error).__name__,detail=str(error),phase='cgroup membership')])
        check(False,'broker process/cgroup snapshot incomplete after three attempts')

    def sample_resources(self):
        owner=f'/user.slice/user-{self.uid}.slice/user@{self.uid}.service/app.slice/efs-diag-{self.nonce}.service'
        paths={'owner':owner,'parent':'/system.slice/efs-qual-parent-'+self.nonce+'.service',
               'observer':'/system.slice/efs-input-observer-'+self.nonce+'.service',
               'controller':'/system.slice/efs-input-controller-'+self.nonce+'.service'}
        sample=dict(monotonic=time.monotonic(),cgroups={})
        for name,path in paths.items():
            base=Path('/sys/fs/cgroup')/path.lstrip('/')
            sample['cgroups'][name]={key:(base/key).read_text() for key in ('cpu.stat','cpu.max','memory.current','memory.peak')}
        workload=Path('/sys/fs/cgroup')/owner.lstrip('/')/'workload/cgroup.procs'
        sample['workload_populated']=workload.exists() and bool(workload.read_text().strip())
        check(len(self.resource_samples)<2048,'resource sample bound')
        self.resource_samples.append(sample)
        return sample['workload_populated']

    def serve(self):
        connection,_=self.socket.accept()
        with connection:
            connection.settimeout(20)
            reply={'nonce':self.nonce,'root_identity':self.identity,'host_identity':self.host}
            try:
                pid,uid,_=credentials(connection);check(uid==self.uid,'inventory peer UID')
                message=receive(connection,4096)
                check(message=={'nonce':self.nonce,'root_identity':self.identity},'inventory request binding')
                with PinnedRoot(self.root) as pinned:check(list(pinned.identity)==self.identity,'inventory root replaced')
                profile=None
                if self.diagnostics:
                    if self.sample_resources():self.workload_samples+=1
                    if self.workload_samples==10 and not self.scan_profile:
                        import cProfile
                        profile=cProfile.Profile()
                before_freeze=time.monotonic()
                with self.frozen(pid):
                    frozen_at=time.monotonic()
                    check(self.allocated is not None,'allocation collector required')
                    allocation=self.allocated()
                    accounted_at=time.monotonic()
                    deadline=time.monotonic()+6
                    def clock():
                        check(time.monotonic()<deadline,'broker snapshot deadline');return time.monotonic()
                    if profile:profile.enable()
                    try:row,groups=self.snapshot(clock)
                    finally:
                        if profile:profile.disable()
                    with capture_deadline(deadline):
                        self.observe_producers(row,groups,clock)
                        clock()
                    scanned_at=time.monotonic()
                self.scan_timings.append(dict(reused_descriptor_tables=len(row.get('frozen_descriptor_tables',{})),freeze_seconds=frozen_at-before_freeze,accounting_seconds=accounted_at-frozen_at,scan_seconds=scanned_at-accounted_at,thaw_seconds=time.monotonic()-scanned_at))
                if self.diagnostics:
                    self.sample_resources()
                    if profile:
                        self.scan_profile=[dict(code=e.code if isinstance(e.code,str) else str((e.code.co_filename,e.code.co_firstlineno,e.code.co_name)),calls=e.callcount,recursive=e.reccallcount,total=e.totaltime,inline=e.inlinetime) for e in profile.getstats()]
                row['infrastructure_tasks']=[]
                for identity in row['processes']:
                    group=groups[str(identity['pid'])].removeprefix('0::')
                    if group in self.infrastructure:
                        with PinnedRoot(Path('/sys/fs/cgroup')/group.lstrip('/')) as pinned:
                            info=os.fstat(pinned.fd)
                            check(info.st_uid==0 and not info.st_mode&0o022,'infrastructure cgroup is delegated/writable')
                        row['infrastructure_tasks'].append(identity)
                reply.update(observation=row,cgroups=groups,allocation=allocation)
            except Exception as error:reply['error']=str(error)
            data=json.dumps(reply).encode();check(len(data)<=MAX_REPLY,'inventory reply bound')
            connection.sendall(data)
    def close(self):
        self.socket.close();self.endpoint.unlink()
