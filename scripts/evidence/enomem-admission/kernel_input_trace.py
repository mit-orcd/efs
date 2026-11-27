"""Qualification-only kernel file-object discovery, with loss/coverage refusal.

Requires independently admitted cgroups and a supported exact kernel. This is
not a general syscall tracer or an execution grant. Raw output stays outside Git.
"""
import re
from readiness import check


def program(nonce):
    check(re.fullmatch('[0-9a-f]{32}',nonce) is not None,'kernel trace nonce')
    scope='''
 $kn=curtask->cgroups->dfl_cgrp->kn; $ours=0; $anchor=0;
 unroll(8) {
  if ($kn != 0) {
   $name=str($kn->name,64);
   if ($name == "efs-qual-parent-NONCE.service" || $name == "efs-diag-NONCE.service") { $ours=1; $anchor=$kn->id; }
   $kn=$kn->parent;
  }
 }
'''.replace('NONCE',nonce)
    regular='''
 $f=args.file;
 if ($ours && $f != 0 && ($f->f_inode->i_mode & 0xf000) == 0x8000 &&
     $f->f_inode->i_sb->s_magic != 0x9fa0 && $f->f_inode->i_sb->s_magic != 0x62656572) {
'''
    emit='''
  @events=count();
  printf("EVENT\\t%llu\\t%llu\\tFILE\\t%d\\t%d\\tOP\\t%u\\t%u\\t%llu\\t%u\\t%u\\tPATH\\n",$anchor,cgroup,pid,tid,
      $f->f_inode->i_sb->s_dev >> 20,$f->f_inode->i_sb->s_dev & 1048575,$f->f_inode->i_ino,$f->f_inode->i_generation,curtask->nsproxy->mnt_ns->ns.inumARGS);
'''
    parts=['config = { max_strlen = 512; perf_rb_pages = 256; }\nBEGIN { printf("READY\\n"); }\n']
    for hook,op in [('security_file_open','OPEN'),('security_mmap_file','MMAP'),('security_file_permission','ACCESS')]:
        body=emit.replace('OP',op)
        if hook=='security_file_permission':
            body=body.replace('PATH','%d\\t%s').replace('ARGS',',args.mask,path($f->f_path)')
        else:body=body.replace('PATH','-').replace('ARGS','')
        if hook=='security_file_open':body=' if (($f->f_flags & 3) != 1 && ($f->f_flags & 0x200000) == 0) {\n'+body+' }\n'
        parts.append('fentry:'+hook+' {\n'+scope+regular+body+' }\n}\n')
    parts.append('tracepoint:sched:sched_process_exec {\n'+scope+' if ($ours) { @events=count(); printf("EVENT\\t%llu\\t%llu\\tEXEC\\t%d\\t%d\\t%s\\n",$anchor,cgroup,pid,tid,str(args.filename)); }\n}\n')
    parts.append('tracepoint:sched:sched_process_fork {\n'+scope+' if ($ours) { @events=count(); printf("EVENT\\t%llu\\t%llu\\tFORK\\t%d\\t%d\\n",$anchor,cgroup,args.parent_pid,args.child_pid); }\n}\n')
    parts.append('tracepoint:sched:sched_process_exit {\n'+scope+' if ($ours) { @events=count(); printf("EVENT\\t%llu\\t%llu\\tEXIT\\t%d\\t%d\\n",$anchor,cgroup,pid,tid); }\n}\n')
    parts.append('END { printf("DONE\\n"); print(@events); clear(@events); }\n')
    return ''.join(parts)


def parse(text,stderr=''):
    check(not stderr.strip(),'kernel observer diagnostics: '+stderr[:200])
    check(len(text.encode())<=256*1024**2 and text.endswith('\n'),'kernel trace bound/truncation')
    lines=[line for line in text.splitlines() if line]
    check(lines and lines[0]=='READY' and lines.count('READY')==1 and lines.count('DONE')==1,'kernel trace boundary')
    events=[];counts=[];done=False
    for line in lines[1:]:
        if line=='DONE':done=True;continue
        match=re.fullmatch(r'@events: (\d+)',line)
        if match:counts.append(int(match[1]));continue
        check(not done,'event after end marker')
        fields=line.split('\t')
        check(len(fields)>3 and fields[0]=='EVENT' and fields[1].isdigit() and fields[2].isdigit(),'kernel cgroup identity')
        anchor,cgroup=map(int,fields[1:3]);fields=fields[3:];kind=fields[0]
        if kind=='FILE':
            check(len(fields) in (10,11),'file event fields')
            _,pid,tid,op,major,minor,inode,generation,mntns,*rest=fields
            check(op in ('OPEN','MMAP','ACCESS') and all(v.isdigit() for v in [pid,tid,major,minor,inode,generation,mntns]),'file event identity')
            row=dict(kind=kind,pid=int(pid),tid=int(tid),op=op,key=(int(major),int(minor),int(inode),int(generation)),mntns=int(mntns))
            if op=='ACCESS':
                check(len(rest)==2 and rest[0].isdigit(),'permission event fields')
                mask,path=rest;check(path.startswith('/') and len(path.encode())<511,'unresolved/truncated kernel path')
                row.update(mask=int(mask),path=path)
            else:check(rest==['-'],'file-object event fields')
        elif kind in ('EXEC','FORK','EXIT'):
            check(len(fields)==(4 if kind=='EXEC' else 3) and fields[1].isdigit() and fields[2].isdigit(),'process event fields')
            row=dict(kind=kind,pid=int(fields[1]),other=int(fields[2]))
            if kind=='EXEC':
                check(fields[3].startswith('/') and len(fields[3].encode())<511,'exec path truncated/unresolved');row['path']=fields[3]
        else:raise ValueError('unknown kernel event')
        row.update(anchor=anchor,cgroup=cgroup);events.append(row)
    check(counts and counts[0]==len(events) and all(v==0 for v in counts[1:]),'kernel event loss/count mismatch')
    check(any(e['kind']=='EXEC' for e in events),'missing initial exec coverage')
    return events
