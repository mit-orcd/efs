"""Qualification-only kernel file-object discovery, with loss/coverage refusal.

Requires independently admitted cgroups and a supported exact kernel. This is
not a general syscall tracer or an execution grant. Raw output stays outside Git.
"""
import re
from readiness import check


def program(nonce):
    check(re.fullmatch('[0-9a-f]{32}',nonce) is not None,'kernel trace nonce')
    scope='''
 $anchor=@anchors[cgroup]; $ours=$anchor!=0;
 if (!$ours) {
 $cg=curtask->cgroups->dfl_cgrp;
 unroll(8) {
  if ($cg != 0) {
   $kn=$cg->kn;
   $name=str($kn->name,64);
   if ($name == "efs-qual-parent-NONCE.service" || $name == "efs-diag-NONCE.service") { $ours=1; $anchor=$kn->id; }
   if ($cg->self.parent != 0) { $cg=$cg->self.parent->cgroup; } else { $cg=(struct cgroup*)0; }
  }
 }
 }
 if ($ours) { @anchors[cgroup]=$anchor; @tracked[tid]=1; }
 else if (@tracked[tid]) { @events=count(); printf("ESCAPE\\t%d\\t%d\\n",pid,tid); }
'''.replace('NONCE',nonce)
    regular='''
 $f=args.file;
 if ($f != 0 && ($f->f_inode->i_mode & 0xf000) == 0x8000 &&
     $f->f_inode->i_sb->s_magic != 0x9fa0 && $f->f_inode->i_sb->s_magic != 0x62656572 && $f->f_inode->i_sb->s_magic != 0x63677270) {
'''
    emit='''
  @events=count();
  printf("EVENT\\t%llu\\t%llu\\t%llu\\tFILE\\t%d\\t%d\\tOP\\t%u\\t%u\\t%llu\\t%u\\t%u\\t%llu\\t%u\\t%u\\t%u\\t%llu\\t%u\\tPATH\\n",$anchor,cgroup,nsecs,pid,tid,
      $f->f_inode->i_sb->s_dev >> 20,$f->f_inode->i_sb->s_dev & 1048575,$f->f_inode->i_ino,$f->f_inode->i_generation,curtask->nsproxy->mnt_ns->ns.inum,$f->f_inode->i_sb->s_magic,$f->f_inode->i_nlink,$exe->f_inode->i_sb->s_dev >> 20,$exe->f_inode->i_sb->s_dev & 1048575,$exe->f_inode->i_ino,$exe->f_inode->i_generationARGS);
'''
    parts=['config = { max_strlen = 512; perf_rb_pages = 256; }\nBEGIN { printf("READY\\n"); }\n']
    for hook,op in [('security_file_open','OPEN'),('security_mmap_file','MMAP'),('security_file_permission','ACCESS')]:
        body=emit.replace('OP',op)
        if hook=='security_file_permission':
            body=body.replace('PATH','%d\\t%s\\t%u').replace('ARGS',',args.mask,path($f->f_path),$mount->mnt_id')
        elif hook=='security_file_open':
            body=body.replace('PATH','%llu\\t%u\\t%u\\t%u\\t%u').replace('ARGS',',$f->f_path.mnt->mnt_root->d_inode->i_ino,$mount->mnt_id,$f->f_mode,$stable,$depth').replace('cgroup,nsecs,pid,tid','cgroup,$stamp,pid,tid')
            walk=''' $mount=(struct mount*)((uint64)$f->f_path.mnt - offsetof(struct mount,mnt));
 $stamp=nsecs; $stable=0; $depth=0;
 if ($f->f_mode & 0x100000) {
  $d=$f->f_path.dentry; $stable=1;
'''
            for i in range(16):
                walk+=f" @walk_dentry[tid,{i}]=(uint64)$d; @walk_sequence[tid,{i}]=$d->d_seq.seqcount.sequence;\n"
                walk+=f" if ($d!=$d->d_parent) {{ @events=count(); printf(\"EVENT\\t%llu\\t%llu\\t%llu\\tDENTRY\\t%d\\t%d\\t%d\\t%u\\t%s\\n\",$anchor,cgroup,$stamp,pid,tid,{i},$d->d_name.len,str($d->d_name.name,128)); if ($d->d_name.len>=128) {{ $stable=0; }} $depth++; $d=$d->d_parent; }}\n"
            walk+=' if ($d!=$d->d_parent || $d!=$f->f_inode->i_sb->s_root) { $stable=0; }\n'
            for i in range(16):
                walk+=f" $original=(struct dentry*)@walk_dentry[tid,{i}]; $seq=@walk_sequence[tid,{i}]; if (($seq&1) || $seq!=$original->d_seq.seqcount.sequence) {{ $stable=0; }} delete(@walk_dentry[tid,{i}]); delete(@walk_sequence[tid,{i}]);\n"
            walk+=' }\n'
            body=walk+body
        else:body=body.replace('PATH','%u').replace('ARGS',',$mount->mnt_id')
        if hook=='security_file_open':body=' if ((($f->f_flags & 3) != 1 && ($f->f_flags & 0x200000) == 0) || ($f->f_mode & 0x100000)) {\n'+body+' }\n'
        parts.append('fentry:'+hook+' {\n'+regular+scope+' if ($ours) { $exe=curtask->mm->exe_file; $mount=(struct mount*)((uint64)$f->f_path.mnt - offsetof(struct mount,mnt));\n'+body+' } }\n}\n')
    parts.append('rawtracepoint:sched_process_exec {\n'+scope+' if ($ours) { $ef=((struct linux_binprm*)arg2)->file; @events=count(); printf("EVENT\\t%llu\\t%llu\\t%llu\\tEXEC\\t%d\\t%d\\t%s\\t%u\\t%u\\t%llu\\t%u\\n",$anchor,cgroup,nsecs,pid,tid,str(((struct linux_binprm*)arg2)->filename),$ef->f_inode->i_sb->s_dev >> 20,$ef->f_inode->i_sb->s_dev & 1048575,$ef->f_inode->i_ino,$ef->f_inode->i_generation); }\n}\n')
    parts.append('tracepoint:sched:sched_process_fork {\n'+scope+' if ($ours) { @tracked[args.child_pid]=1; @events=count(); printf("EVENT\\t%llu\\t%llu\\t%llu\\tFORK\\t%d\\t%d\\n",$anchor,cgroup,nsecs,args.parent_pid,args.child_pid); }\n}\n')
    parts.append('tracepoint:sched:sched_process_exit {\n'+scope+' if ($ours) { @events=count(); printf("EVENT\\t%llu\\t%llu\\t%llu\\tEXIT\\t%d\\t%d\\n",$anchor,cgroup,nsecs,pid,tid); delete(@tracked[tid]); }\n}\n')
    parts.append('tracepoint:syscalls:sys_enter_io_uring_setup {\n'+scope+' if ($ours) { @events=count(); printf("UNSUPPORTED_IO_URING\\n"); }\n}\n')
    parts.append('END { printf("DONE\\n"); print(@events); clear(@events); clear(@tracked); clear(@anchors); clear(@walk_dentry); clear(@walk_sequence); }\n')
    return ''.join(parts)


def parse(text,stderr=''):
    check(not stderr.strip(),'kernel observer diagnostics: '+stderr[:200])
    check(len(text.encode())<=256*1024**2 and text.endswith('\n'),'kernel trace bound/truncation')
    lines=[line for line in text.splitlines() if line]
    check(lines and lines[0]=='READY' and lines.count('READY')==1 and lines.count('DONE')==1,'kernel trace boundary')
    events=[];counts=[];done=False;objects={}
    def shared(value):
        check(len(objects)<262144,'trace distinct-object bound')
        return objects.setdefault(value,value)
    for line in lines[1:]:
        if line=='DONE':done=True;continue
        match=re.fullmatch(r'@events: (\d+)',line)
        if match:
            check(done,'counter before observer end');counts.append(int(match[1]));continue
        check(not done,'event after end marker')
        fields=line.split('\t')
        check(len(fields)>4 and fields[0]=='EVENT' and all(x.isdigit() for x in fields[1:4]),'kernel cgroup identity')
        anchor,cgroup,timestamp=map(int,fields[1:4]);fields=fields[4:];kind=fields[0]
        if kind=='FILE':
            check(len(fields) in (16,18,20),'file event fields')
            _,pid,tid,op,major,minor,inode,generation,mntns,magic,nlink,emajor,eminor,eino,egen,*rest=fields
            check(op in ('OPEN','MMAP','ACCESS') and all(v.isdigit() for v in [pid,tid,major,minor,inode,generation,mntns,magic,nlink,emajor,eminor,eino,egen]),'file event identity')
            row=dict(kind=kind,pid=int(pid),tid=int(tid),op=op,key=(int(major),int(minor),int(inode),int(generation)),mntns=int(mntns),magic=int(magic),nlink=int(nlink),exe_key=tuple(map(int,(emajor,eminor,eino,egen))))
            if op=='ACCESS':
                check(len(rest)==3 and rest[0].isdigit() and rest[2].isdigit(),'permission event fields')
                mask,path,mount=rest;row['mount_id']=int(mount);check(path.startswith('/') and len(path.encode())<511,'unresolved/truncated kernel path')
                row.update(mask=int(mask),path=path)
            elif op=='OPEN':
                check(len(rest)==5 and all(x.isdigit() for x in rest),'open mount/path fields')
                row.update(mount_root_inode=int(rest[0]),mount_id=int(rest[1]),mode=int(rest[2]),walk_stable=int(rest[3]),walk_depth=int(rest[4]))
            else:
                check(len(rest)==1 and rest[0].isdigit(),'mapping mount fields');row['mount_id']=int(rest[0])
        elif kind=='DENTRY':
            check(len(fields)==6 and all(x.isdigit() for x in fields[1:5]),'dentry fields')
            _,pid,tid,index,length,name=fields
            check(0<int(length)<128 and len(name.encode())==int(length) and '/' not in name and name not in ('.','..'),'truncated/ambiguous component')
            row=dict(kind=kind,pid=int(pid),tid=int(tid),index=int(index),name=name)
        elif kind in ('EXEC','FORK','EXIT'):
            check(len(fields)==(8 if kind=='EXEC' else 3) and fields[1].isdigit() and fields[2].isdigit(),'process event fields')
            row=dict(kind=kind,pid=int(fields[1]),other=int(fields[2]))
            if kind=='EXEC':
                check(fields[3].startswith('/') and len(fields[3].encode())<511,'exec path truncated/unresolved');row['path']=fields[3]
                check(all(x.isdigit() for x in fields[4:]),'exec file identity');row['exe_key']=tuple(map(int,fields[4:]))
        else:raise ValueError('unknown kernel event')
        for field in ('key','exe_key','path','fs_path','op','pid','tid','other','mntns','magic','mount_root_inode','mount_id','mode'):
            if field in row:row[field]=shared(row[field])
        row.update(anchor=shared(anchor),cgroup=shared(cgroup),timestamp=timestamp);events.append(row)
    check(1<=len(counts)<=2 and counts[0]==len(events) and all(v==0 for v in counts[1:]),'kernel event loss/count mismatch')
    check(any(e['kind']=='EXEC' for e in events),'missing initial exec coverage')
    components={};opened=set()
    for event in events:
        if event['kind']=='DENTRY':
            key=(event['anchor'],event['tid'],event['timestamp']);parts=components.setdefault(key,{})
            check(event['index'] not in parts,'duplicate dentry component');parts[event['index']]=event['name']
    for event in events:
        if event['kind']=='FILE' and event['op']=='OPEN':
            key=(event['anchor'],event['tid'],event['timestamp']);check(key not in opened,'duplicate open traversal identity');opened.add(key);parts=components.get(key,{})
            depth=event['walk_depth'];check(set(parts)==set(range(depth)),'missing dentry component')
            event['fs_path']='/'+'/'.join(parts[i] for i in reversed(range(depth))) if event['walk_stable']==1 else '-'
    check(set(components)<=opened,'orphan dentry traversal')
    return events


def assess(events,bindings,manifest,mount_namespace,owned_roots,accepted=False,preexisting_external=None,runtime_policy=None,root_filesystem=None,peer_views=None):
    """Bind observed file objects to a PRE-execution manifest, or report gaps.

    Discovery never yields PASS. It returns candidate paths and unresolved keys;
    a later run must freeze them before starting either execution root.
    """
    from external_inputs import verify
    anchors={int(row['inode']):int(row['MainPID']) for row in bindings}
    check(len(anchors)==2 and all(k>1 and v>1 for k,v in anchors.items()),'two independent live cgroup bindings required')
    check(all(e['anchor'] in anchors for e in events),'unexpected cgroup anchor')
    for anchor,pid in anchors.items():
        check(any(e['kind']=='EXEC' and e['anchor']==anchor and e['pid']==pid for e in events),'missing execution-root startup')
        check(any(e['kind']=='EXIT' and e['anchor']==anchor and e['pid']==pid and e['other']==pid for e in events),'execution root not retired')
    # Per-CPU delivery may reorder records. Resolve the fork graph to roots
    # without treating membership in an arbitrary cycle as ancestry proof.
    check(len(set(anchors.values()))==2,'execution roots share a PID')
    owners={pid:anchor for anchor,pid in anchors.items()}
    forks=[e for e in events if e['kind']=='FORK']
    children=[e['other'] for e in forks]
    check(len(set(children))==len(children) and not set(children)&set(owners),'reused/root child PID')
    pending=forks[:]
    while pending:
        remaining=[]
        for event in pending:
            parent,child=event['pid'],event['other']
            if parent not in owners:remaining.append(event);continue
            check(owners[parent]==event['anchor'],'cross-anchor fork parent')
            owners[child]=event['anchor']
        check(len(remaining)<len(pending),'unrooted fork graph or cycle')
        pending=remaining
    for event in events:
        check(owners.get(event['pid'])==event['anchor'],'process without bound-root ancestry')
        if event['kind'] in ('FILE','DENTRY'):check(owners.get(event['tid'])==event['anchor'],'thread without bound-root ancestry')
        if event['kind'] in ('EXEC','EXIT'):check(owners.get(event['other'])==event['anchor'],'unbound process/thread identity')
    ended={e['other'] for e in events if e['kind']=='EXIT'}
    check(set(children)<=ended,'unretired/missing descendant exit')
    known={(*row['device'],row['metadata'][1],row['generation']):path for path,row in manifest.items()}
    trusted=[];trusted_indexes=set()
    for index,event in enumerate(events):
        if event['kind']=='FILE' and event.get('magic')==0x50494446:
            check(event['op']=='OPEN' and event['key'][0]==0 and event['key'][3]==0,'unsupported PIDFS operation/identity')
            check(event['mntns']==mount_namespace,'unqualified kernel-handle namespace')
            trusted_indexes.add(index);trusted.append(dict(category='kernel-process-handle',event=event))
    if runtime_policy is not None:
        check(runtime_policy.get('name')=='systemd-live-launch-control-v1','unknown runtime trust policy')
        executor=runtime_policy.get('executor')
        check(executor in manifest,'systemd executor absent from prelaunch manifest')
        row=manifest[executor];executor_key=(*row['device'],row['metadata'][1],row['generation'])
        windows={}
        for anchor,pid in anchors.items():
            starts=sorted((e for e in events if e['kind']=='EXEC' and e['pid']==pid),key=lambda e:e['timestamp'])
            check(len(starts)>=2 and tuple(starts[0]['exe_key'])==executor_key,'initial systemd executor not proved')
            check(starts[0]['timestamp']<starts[1]['timestamp'],'ambiguous startup interval')
            windows[anchor]=(starts[0]['timestamp'],starts[1]['timestamp'])
        def startup(event):
            low,high=windows[event['anchor']]
            return (event['pid']==anchors[event['anchor']] and event['tid']==event['pid'] and event['cgroup']==event['anchor'] and
                    low<=event['timestamp']<high and tuple(event['exe_key'])==executor_key and
                    event['mntns']==mount_namespace and event['magic']==0x01021994 and event['nlink']==0)
        # Only an attributed read admits the exact object within this interval.
        # Every OPEN/MMAP/ACCESS event must independently satisfy the same scope.
        objects={(e['anchor'],tuple(e['key'])) for e in events if e['kind']=='FILE' and
                 e['op']=='ACCESS' and e.get('mask')==4 and
                 e.get('path')=='/memfd:sd-executor-state (deleted)' and startup(e)}
        for index,event in enumerate(events):
            if event['kind']!='FILE' or (event['anchor'],tuple(event['key'])) not in objects:continue
            check(startup(event),'startup control object used outside trusted interval/process')
            check(event['op'] in ('OPEN','MMAP') or (event.get('mask')==4 and
                  event.get('path')=='/memfd:sd-executor-state (deleted)'),'startup control operation/path')
            trusted_indexes.add(index)
            trusted.append(dict(category='trusted-systemd-live-launch-control',event=event))
    paths={};owner_keys=set();created=set();needed=set()
    def owned(path):
        path=path.removesuffix(' (deleted)')
        return any(path==root or path.startswith(root+'/') for root in owned_roots)
    for index,event in enumerate(events):
        if event['kind']!='FILE' or index in trusted_indexes:continue
        check(event['mntns']==mount_namespace,'unqualified file mount namespace')
        key=tuple(event['key'])
        if event['op']=='OPEN' and event.get('mode',0)&(1<<20):created.add(key)
        if event['op'] in ('OPEN','MMAP') or event.get('mask',0)&4:needed.add(key)
        if event['op']=='OPEN' and event.get('mode',0)&(1<<20) and root_filesystem is not None and list(key[:2])==root_filesystem['device']:
            check(event['mount_root_inode']==root_filesystem['inode'] and event['mount_id']==root_filesystem['mount_id'],'unqualified open mount root/alias')
            path=event['fs_path'];check(path!='-' and event['nlink']>0,'unresolved/deleted root-filesystem open path')
            if owned(path):owner_keys.add(key)
            else:paths.setdefault(key,set()).add(path)
        if event['op']=='ACCESS':
            path=event['path']
            if owned(path):owner_keys.add(key)
            elif event['mask']&4:
                check(not path.endswith(' (deleted)'),'deleted external input')
                paths.setdefault(key,set()).add(path)
    # An external read takes precedence over an owner path for the same inode.
    if accepted:check(preexisting_external is not None,'pre-execution inode census required')
    old={tuple(map(int,k.split(':'))) if isinstance(k,str) else tuple(k) for k in (preexisting_external or ())}
    external=needed-(owner_keys & created - set(paths) - old)
    cross=[]
    if peer_views is not None:
        from peer_view_inputs import dependencies
        cross=dependencies(peer_views,events,owners,mount_namespace,external-set(known))
        external-={tuple(row['consumer_key']) for row in cross}
    unresolved=external-set(known)
    candidates=sorted({path for key in external for path in paths.get(key,())})
    if accepted:
        check(not unresolved,'observed input absent from pre-execution manifest')
        verify(manifest)
    return dict(verdict='PASS' if accepted else 'DISCOVERY_ONLY',
                scope='persistent observed file inputs plus explicitly trusted systemd launch control' if runtime_policy else 'observed regular-file read/exec/mapping inputs',trusted_runtime=trusted,cross_view_dependencies=cross,
                candidates=candidates,unresolved=[list(k) for k in sorted(unresolved)],
                external_files=len(external),owner_files=len(needed-external))
