"""Concrete Linux campaign driver. Imported/tested locally, never auto-activated.

Requires an already admitted nonce-named delegated systemd unit. Parent creation
of that unit is an explicit future activation; this module never creates one.
No live qualification has occurred. Namespace/reference proof fails closed when
host visibility cannot be independently established. Payloads are never pruned.
"""
import json,os,re,secrets,signal,socket,stat,subprocess,time,types
from pathlib import Path
from artifacts import BuildArtifacts,CaptureFile,file_hash
from campaign_contract import COMPONENTS,validate_runtime,build_identity
from containment import PinnedRoot,Hierarchy,digest,lease_check
from linux_backend import LinuxCgroup,OwnedChild,inventory
from readiness import check


def read_json(path,limit=65536):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd);check(stat.S_ISREG(info.st_mode) and info.st_size<=limit,'bounded regular JSON')
        data=os.read(fd,limit+1);check(len(data)<=limit,'JSON bound')
        def pairs(items):
            result={}
            for k,v in items:check(k not in result,'duplicate JSON key');result[k]=v
            return result
        return json.loads(data,object_pairs_hook=pairs,parse_constant=lambda x:(_ for _ in ()).throw(ValueError('nonfinite JSON')))
    finally:os.close(fd)


class LinuxCampaignDriver:
    def __init__(self,plan,nonce,inputs,clock=time.monotonic):
        self.plan=plan;self.nonce=nonce;self.inputs=inputs;self.clock=clock
        self.root=Path(plan['root']);self.unit='efs-diag-'+nonce+'.service'
        self.pinned=None;self.owner_digest=None;self.hierarchy=None;self.fs=None
        self.children={};self.logs={};self.captures={};self.identities={};self.mounts={}
        self.artifacts=BuildArtifacts(self.root,inputs['source_digest'],inputs['build_digest'],inputs['required_source_files'])
        self.runtime_initial=None;self.inspector=None;self.interrupted=False;self.started=clock()
    def input_identity(self):
        check(self.artifacts.source_identity()['digest']==self.inputs['source_digest'],'frozen source identity')
        for path,expected in self.inputs['external_files'].items():check(file_hash(path)==expected,'external tool/runtime identity')
        check(set(self.plan['tools'].values())<=set(self.inputs['external_files']),'missing executable/helper identity')
        check(self.inputs['build_digest']==build_identity(self.plan,self.inputs),'build-input manifest digest')
        # Caller exports every project helper; loader and libraries are separately
        # explicit external_files entries. Qualification must verify that closure.
        return digest(self.inputs)
    def command(self,args,seconds=4):
        check(seconds>0,'helper deadline')
        # Helpers inherit the supervisor leaf and outer systemd resource limits.
        return subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                              timeout=seconds,check=True,env={'PATH':'/usr/bin:/bin','LC_ALL':'C','XDG_RUNTIME_DIR':'/run/user/'+str(os.getuid()),'DBUS_SESSION_BUS_ADDRESS':'unix:path=/run/user/'+str(os.getuid())+'/bus'}).stdout
    def runtime(self):
        fields=('Id','InvocationID','MainPID','ControlGroup','MemoryMax','MemorySwapMax',
                'CPUQuotaPerSecUSec','RuntimeMaxUSec','KillMode','Restart','Delegate')
        text=self.command([self.plan['tools']['systemctl'],'--user','show',self.unit,*['--property='+p for p in fields]])
        raw=dict(line.split('=',1) for line in text.splitlines() if '=' in line)
        check(set(raw)==set(fields),'systemd properties incomplete')
        row={'nonce':self.nonce,'unit':raw['Id'],'invocation':raw['InvocationID'],
             'main_pid':int(raw['MainPID']),'control_group':raw['ControlGroup'],
             'memory_max':int(raw['MemoryMax']),'swap_max':int(raw['MemorySwapMax']),
             'cpu_quota_us':2000000 if raw['CPUQuotaPerSecUSec'] in ('2s','2000000') else -1,
             'runtime_us':1200000000 if raw['RuntimeMaxUSec'] in ('20min','1200000000') else -1,
             'kill_mode':raw['KillMode'],'restart':raw['Restart'],'delegated':raw['Delegate']=='yes'}
        check(row['main_pid']==os.getpid(),'not the manifest supervisor')
        return validate_runtime(row,self.nonce,self.runtime_initial)
    def preflight(self,plan,grant):
        check(os.uname().sysname=='Linux','Linux required')
        check(plan==self.plan and grant['nonce']==self.nonce,'campaign identity')
        check(self.root.name=='efs-enomem-'+self.nonce,'fresh nonce root required')
        self.input_identity();self.runtime_initial=self.runtime()
        self.pinned=PinnedRoot(self.root)
        check(set(os.listdir(self.pinned.fd))=={'source','input'},'owner root is not a fresh staged input')
        with PinnedRoot(self.root/'input') as inputs:
            check(os.fstat(inputs.fd).st_uid==os.geteuid(),'input owner mismatch')
        check(os.fstat(self.pinned.fd).st_uid==os.geteuid() and stat.S_IMODE(os.fstat(self.pinned.fd).st_mode)==0o700,'private root ownership/mode')
        check(self.inventory_safe(),'preflight visibility/foreign work')
        check(self.ports_free(),'reserved port occupied')
    def close_preflight(self):
        if self.pinned:self.pinned.close();self.pinned=None
    def claim(self,nonce,grant_digest):
        self.pinned.claim(nonce,grant_digest)
        self.owner_digest=file_hash(self.root/'owner.json',65536)
        self.claimed_grant=grant_digest
    def owner_check(self):
        check(self.pinned is not None and self.owner_digest is not None,'owner not acquired')
        self.pinned.verify();check(file_hash(self.root/'owner.json',65536)==self.owner_digest,'owner record changed')
    def lease(self):
        check(not self.interrupted,'supervisor interrupted')
        return read_json(self.root/'input/lease.json',4096)
    def create_hierarchy(self):
        self.owner_check();path=Path('/sys/fs/cgroup')/self.runtime_initial['control_group'].lstrip('/')
        self.fs=LinuxCgroup(path,self.nonce)
        self.fs.mkdir('supervisor');self.fs.write('supervisor/cgroup.procs',str(os.getpid()))
        self.hierarchy=Hierarchy(self.fs,self.nonce,supervisor_precreated=True);self.hierarchy.create()
    def verify_hierarchy(self):self.hierarchy.verify()
    def prepare_build(self):
        self.owner_check()
        def continue_copy():
            check(self.clock()-self.started<1200,'campaign deadline during staging')
            lease_check(self.lease(),self.nonce,self.claimed_grant,time.time())
        row=self.artifacts.stage(continue_copy)
        for part in ('stores','logs','evidence'):(self.root/part).mkdir(mode=0o700,exist_ok=True)
        self.fresh_stores={}
        for role in ('node1','node2','node3'):
            path=self.root/'stores'/role;path.mkdir(mode=0o700,exist_ok=False);st=path.stat()
            self.fresh_stores[role]=dict(path=str(path),device=st.st_dev,inode=st.st_ino,fresh=True)
        (self.root/'evidence/fresh-stores.json').write_text(json.dumps(self.fresh_stores))
        for name in ('mount1','mount2'):(self.root/name).mkdir(mode=0o700,exist_ok=False)
        (self.root/'evidence/build-input.json').write_text(json.dumps(row,sort_keys=True)+'\n')
    def verify_build(self):
        self.owner_check();self.input_identity()
        row=self.artifacts.verify_build()
        (self.root/'evidence/build-identity.json').write_text(json.dumps(row,sort_keys=True)+'\n')
    def spawn(self,role,args,env):
        self.owner_check();check(role not in self.children,'duplicate role')
        path=args[0]
        expected=self.artifacts.executable_digest(path) if role.startswith(('node','client')) else self.inputs['external_files'][path]
        check(file_hash(path)==expected,'executable changed')
        full_env={'PATH':'/usr/bin:/bin','LC_ALL':'C',**env,'EFS_CAMPAIGN_NONCE':self.nonce,'PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1'};pass_fds=();producer=secrets.token_hex(16)
        if role.startswith('client'):
            capture=CaptureFile(self.root/'evidence',role+'.jsonl');self.captures[role]=capture
            producer=secrets.token_hex(16)
            full_env.update(EFS_CAPTURE_NONCE=self.nonce,EFS_CAPTURE_PRODUCER=producer,EFS_CAPTURE_FD=str(capture.write_fd))
            pass_fds=(capture.write_fd,)
        log=os.open(self.root/'logs'/(role+'.log'),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        self.logs[role]=log
        child=OwnedChild(self.hierarchy,role,path,expected,args,full_env,self.pinned,log,pass_fds)
        self.children[role]=child
        if role.startswith(('node','client')):
            self.identities[role]={'nonce':self.nonce,'producer_instance':producer,'build_digest':self.inputs['build_digest'],
                'source_digest':self.inputs['source_digest'],'process_start_digest':digest(child.identity),'pid':child.pid}
        return child
    def identity(self,child):
        return next(v for role,v in self.identities.items() if self.children[role] is child)
    def poll(self,child):return child.poll()
    def local_mounts(self):
        result={}
        text=Path('/proc/self/mountinfo').read_text()
        check(len(text)<=1024*1024,'mountinfo size')
        for line in text.splitlines():
            f=line.split();check(len(f)>=10 and '-' in f,'mountinfo syntax')
            path=re.sub(r'\\([0-7]{3})',lambda m:chr(int(m[1],8)),f[4])
            if path in self.plan['mounts']:
                check(path not in result and f[f.index('-')+1].startswith('fuse'),'unexpected mount')
                result[path]={'mount_id':int(f[0]),'path':path,'device':f[2]}
        return result
    def ready(self,role):
        if role.startswith('node'):
            i=int(role[-1])-1
            try:
                with socket.create_connection(('127.0.0.1',self.plan['ports'][i]),timeout=.2):return True
            except OSError:return None
        path=self.plan['mounts'][int(role[-1])-1];row=self.local_mounts().get(path)
        if row:
            row['producer']=self.identities[role];row['mount_namespace']=os.stat('/proc/self/ns/mnt').st_ino;self.mounts[role]=row
            (self.root/'evidence'/(role+'-mounted.json')).write_text(json.dumps(row,sort_keys=True)+'\n')
        return row
    def verify_cluster(self):
        exe=str(self.root/'build/efs-mgmt');self.artifacts.executable_digest(exe)
        rows=[]
        for index,port in enumerate(self.plan['ports'],1):
            text=self.command([exe,'raft-status','127.0.0.1:'+str(port)])
            groups={int(g):(int(hosted),int(voters,16),int(joint)) for g,hosted,voters,joint in
                    re.findall(r'group (\d+) hosted=(\d+) .*?voters=(0x[0-9a-f]+) joint=(\d+)',text)}
            if groups!={0:(1,7,0),2:(1,7,0)}:return False
            header=re.search(r'node (\d+) root=(\d+) salt=(\d+) groups=(\d+)',text)
            if not header or int(header[1])!=index or int(header[2])!=1 or int(header[3])==0:return False
            role='node'+str(index);store=self.fresh_stores[role];st=Path(store['path']).stat()
            check((st.st_dev,st.st_ino)==(store['device'],store['inode']),'fresh store directory replaced')
            rows.append(dict(role=role,endpoint='127.0.0.1:'+str(port),export_salt=int(header[3]),producer=self.identities[role],store=store,raft_status=text))
        if len({r['export_salt'] for r in rows})!=1:return False
        (self.root/'evidence/cluster-identity.json').write_text(json.dumps(dict(nonce=self.nonce,build_digest=self.inputs['build_digest'],source_digest=self.inputs['source_digest'],nodes=rows)))
        return True
    def accounting(self):
        if self.inputs.get('inventory_socket'):
            from privileged_inventory import request
            self.pending_snapshot=request(self.inputs['inventory_socket'],self.nonce,self.pinned.identity,self.inputs['host_identity'])
            return self.pending_snapshot[2]
        # Imported inspector must be inside the frozen source manifest; it is not
        # taken from an arbitrary sibling checkout at runtime.
        if self.inspector is None:
            helper=self.root/'source/scripts/evidence/cgroup-budget/store_inspection.py'
            check('scripts/evidence/cgroup-budget/store_inspection.py' in self.inputs['required_source_files'],'accounting helper not pinned')
            self.inspector=types.ModuleType('owned_store_inspection')
            self.inspector.__file__=str(helper)
            exec(compile(helper.read_bytes(),str(helper),'exec'),self.inspector.__dict__)
        result={}
        for name in COMPONENTS:
            p=self.root/name
            if not p.exists():result[name]=0;continue
            row=self.inspector.inspect_store(p)
            check(row.get('ok') is True,'allocation measurement failed');result[name]=row['bytes']
        # Root metadata/owner files/mountpoint directories must also be charged.
        # Whole-root measurement refuses traversing FUSE mounts in the kernel.
        whole=self.inspector.inspect_store(self.root);check(whole.get('ok') is True,'root allocation measurement')
        check(whole['bytes']>=sum(result.values()),'allocation snapshot changed')
        result['evidence']+=whole['bytes']-sum(result.values())
        return result
    def inventory_safe(self):
        endpoint=self.inputs.get('inventory_socket')
        if endpoint:
            from privileged_inventory import request
            snapshot=getattr(self,'pending_snapshot',None)
            self.pending_snapshot=None
            row,groups,_=snapshot if snapshot is not None else request(endpoint,self.nonce,self.pinned.identity,self.inputs['host_identity'])
        else:
            row=inventory(self.root,expected_host=self.inputs.get('host_identity'));groups=None
        if not row['complete'] or row['closure_proved'] is not True:
            self.inventory_failure={'errors':row.get('errors',[])};return False
        baseline=self.inputs.get('host_processes',[])
        cgroup=self.runtime_initial['control_group'] if self.runtime_initial else None
        for identity in row['processes']:
            # Kernel workers are still inventoried, but are not foreign user
            # workloads. PF_KTHREAD is observed by the root scanner, never
            # inferred from a process name or membership in the root cgroup.
            if identity in baseline or identity in row.get('kernel_tasks',[]) or identity in row.get('infrastructure_tasks',[]):continue
            text=groups[str(identity['pid'])] if groups is not None else Path('/proc',str(identity['pid']),'cgroup').read_text().strip()
            if not cgroup or not (text=='0::'+cgroup or text.startswith('0::'+cgroup+'/')):
                self.inventory_failure={'foreign_process':identity,'cgroup':text};return False
        # Before acquiring any client, a mounted owner path cannot be adopted.
        if not self.children and row['mounts']:return False
        local=self.local_mounts();namespace=os.readlink('/proc/self/ns/mnt')
        allowed={str(m['mount_id']) for path,m in local.items() if
                 'client'+str(self.plan['mounts'].index(path)+1) in self.children}
        devices={m['device'] for path,m in local.items() if str(m['mount_id']) in allowed}
        for mount in row['mounts']:
            local_owned=mount['namespace']==namespace and mount['mount_id'] in allowed
            # Shared propagation clones have new mount IDs but refer to the
            # same FUSE superblock at the same admitted mountpoint. Retirement
            # still requires every copy to disappear, in every namespace.
            propagated=mount.get('device') in devices and mount.get('path') in self.plan['mounts']
            if not (local_owned or propagated):
                self.inventory_failure={'unowned_mount':mount};return False
        return True
    def workload_result(self):return read_json(self.root/'evidence/workload/result.json').get('complete') is True
    def stop_roles(self,roles,end):
        children=[self.children[r] for r in roles if r in self.children]
        for child in children:child.signal(signal.SIGTERM)
        grace=min(end,self.clock()+5)
        while any(c.poll() is None for c in children) and self.clock()<grace:time.sleep(.05)
        forced=False
        for child in children:
            if child.poll() is None:child.signal(signal.SIGKILL);forced=True
        while any(c.poll() is None for c in children):
            check(self.clock()<end,'owned child stop deadline');time.sleep(.05)
        if self.fs:
            for role in roles:
                if role not in self.fs.children:continue
                def populated():return dict(line.split() for line in self.fs.read(role+'/cgroup.events').splitlines()).get('populated')!='0'
                if populated():self.fs.write(role+'/cgroup.kill','1');forced=True
                while populated():
                    check(self.clock()<end,'role descendants remain before unmount');time.sleep(.01)
        check(not forced,'forced child shutdown required')
    def normal_unmount(self,role,path,observed,argv,end):
        self.owner_check();child=self.children[role];current=self.local_mounts().get(path)
        if current:
            known=observed or self.mounts.get(role)
            # Partial mount without established identity is retained, not adopted.
            check(known is not None and current['mount_id']==known['mount_id'],'unproven/replaced partial mount')
            self.command(argv,min(10,end-self.clock())) # normal -u only, never -z/-l/-f
        while child.poll() is None:
            check(self.clock()<end,'client exit deadline');time.sleep(.05)
        check(path not in self.local_mounts() and child.poll()==0,'unclean normal unmount')
        return True
    def collect_captures(self,children):
        for role in ('client1','client2'):
            row=self.captures[role].collect(self.identities[role],self.children[role].poll())
            if role=='client1':check(row['requests']>0,'writer client produced no admission observations')
        return True
    def stop_all(self,end):
        self.owner_check()
        stop_error=None
        try:self.stop_roles(list(self.children),end)
        except Exception as error:stop_error=error
        # Only known role subtrees: never cgroup.kill on the supervisor parent.
        if self.fs:
            roles=[role for role in self.fs.children if role!='supervisor']
            for role in roles:self.fs.write(role+'/cgroup.kill','1')
            for role in roles:
                while dict(line.split() for line in self.fs.read(role+'/cgroup.events').splitlines()).get('populated')!='0':
                    check(self.clock()<end,'role descendants remain');time.sleep(.05)
        if stop_error is not None:raise stop_error
    def ports_free(self):
        held=[]
        try:
            for port in self.plan['ports']:
                sock=socket.socket();held.append(sock);sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                sock.bind(('127.0.0.1',port));sock.listen(1)
            return True
        except OSError:return False
        finally:
            for sock in held:sock.close()
    def retirement(self,runtime):
        self.owner_check();validate_runtime(self.runtime(),self.nonce,runtime)
        for role in self.fs.children:
            if role=='supervisor':continue
            events=dict(line.split() for line in self.fs.read(role+'/cgroup.events').splitlines())
            check(events.get('populated')=='0','role subtree remains populated')
        # Parent can only inspect MainPID=0 after this process releases handles
        # and exits. Preserve a pending result, never manufacture self-retirement.
        self.release_handles()
        return {'pending_outer':True,'descendants_stopped':True}
    def release_handles(self):
        for child in self.children.values():child.close()
        for capture in self.captures.values():capture.close()
        for fd in self.logs.values():os.close(fd)
        if self.fs:self.fs.close()
        if self.pinned:self.pinned.close()
