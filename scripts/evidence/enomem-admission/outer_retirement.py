"""Read-only outer-parent collection after the campaign supervisor exits.

Never stops a service, unmounts, deletes a tree, or adopts a replacement unit.
A successful receipt retains all data. Systemd and global procfs paths are Linux
qualification surfaces; local tests exercise their parsers and refusal behavior.
"""
import json,os,stat,subprocess
from pathlib import Path
from artifacts import file_hash
from containment import PinnedRoot
from linux_backend import inventory
from retirement import validate_retirement
from readiness import check


def parse_unit(text,before):
    rows={}
    for line in text.splitlines():
        key,separator,value=line.partition('=')
        check(separator and key not in rows,'unit property syntax/duplicate');rows[key]=value
    check(set(rows)=={'Id','InvocationID','ControlGroup','MainPID','ActiveState'},'outer unit properties')
    check(rows['Id']==before['unit'] and rows['InvocationID']==before['invocation'],'retirement unit replaced')
    check(rows['MainPID']=='0' and rows['ActiveState'] in ('inactive','failed'),'unit is still active')
    check(rows['ControlGroup'] in ('',before['control_group']),'retirement cgroup replaced')
    return {'unit':rows['Id'],'invocation':rows['InvocationID'],'control_group':before['control_group'],
            'main_pid':0,'active_state':rows['ActiveState']}


def cgroup_members(root):
    """A removed cgroup cannot contain a live process. Existing children must all
    be enumerated and empty. Names are descriptor-pinned; symlinks are refused.
    """
    root=Path(root);result={}
    try:fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    except FileNotFoundError:return {'':[]}
    count=0
    def visit(current,name):
        nonlocal count
        count+=1;check(count<=64,'cgroup descendant bound')
        p=os.open('cgroup.procs',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=current)
        try:
            raw=os.read(p,65537);check(len(raw)<=65536,'cgroup process bound')
            result[name]=[int(s) for s in raw.decode().split()]
        finally:os.close(p)
        for child in os.listdir(current):
            info=os.stat(child,dir_fd=current,follow_symlinks=False)
            check(not stat.S_ISLNK(info.st_mode),'cgroup link')
            if not stat.S_ISDIR(info.st_mode):continue
            c=os.open(child,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=current)
            try:visit(c,name+'/'+child)
            finally:os.close(c)
    try:visit(fd,'')
    finally:os.close(fd)
    return result


def observer_descriptors(pinned,extra):
    """Exempt only same-process directory handles to this exact root or sealed
    stores directory. File handles and arbitrary descendants are never exempted.
    """
    allowed={pinned.fd}
    for fd in extra:
        check(type(fd) is int and fd>=0,'observer descriptor type')
        info=os.fstat(fd);check(stat.S_ISDIR(info.st_mode),'observer handle is not directory')
        if (info.st_dev,info.st_ino)!=pinned.identity:
            stores=os.stat('stores',dir_fd=pinned.fd,follow_symlinks=False)
            check((info.st_dev,info.st_ino)==(stores.st_dev,stores.st_ino) and info.st_uid==0 and
                  stat.S_IMODE(info.st_mode)==0o700,'observer handle not sealed stores')
        allowed.add(fd)
    return allowed


def collect(plan,before,nonce,expected_owner_digest,expected_root_identity,host_identity,
            allocated,ports_free,run=subprocess.run,scan=inventory,cgroup_root=Path('/sys/fs/cgroup'),observer_fds=()):
    """`allocated` and `ports_free` are the same bounded owner-accounting/port
    collectors used by the admitted parent; neither a truthy flag nor an inner
    process exit can substitute for their observations.
    """
    root=Path(plan['root']);exe=plan['tools']['systemctl']
    with PinnedRoot(root) as pinned:
        check(list(pinned.identity)==list(expected_root_identity),'retirement root replaced')
        owner_before=file_hash(root/'owner.json',65536)
        check(owner_before==expected_owner_digest,'retirement owner replaced')
        args=[exe,'--user','show',before['unit'],*['--property='+x for x in ('Id','InvocationID','ControlGroup','MainPID','ActiveState')]]
        result=run(args,capture_output=True,text=True,timeout=4,check=True)
        after=parse_unit(result.stdout,before)
        groups=cgroup_members(cgroup_root/before['control_group'].lstrip('/'))
        after['cgroups']={before['control_group']+suffix:pids for suffix,pids in groups.items()}
        observation=scan(root,expected_host=host_identity)
        # Only this collector's descriptor for the exact pinned owner root is
        # excluded. Any cwd, executable, file descriptor or other PID still blocks.
        allowed=observer_descriptors(pinned,observer_fds)
        refs=[r for r in observation['references'] if not (
            r['pid']==os.getpid() and r.get('tid',r['pid'])==os.getpid() and r['kind']=='fd' and r.get('descriptor') in allowed)]
        usage=allocated();check(type(usage) is int,'retirement allocation value')
        available=ports_free();pinned.verify()
        obs={'nonce':nonce,'owner_digest_before':owner_before,
            'owner_digest_after':file_hash(root/'owner.json',65536),
            'root_identity_before':list(pinned.identity),'root_identity_after':list(pinned.identity),
            'namespace_inventory_complete':observation['complete'] and observation['closure_proved'],
            'user_inventory_complete':observation['complete'] and observation['closure_proved'],
            'mounts':observation['mounts'],'references':refs,'ports_free':available,
            'allocation_bytes':usage,'allocation_complete':True}
        return validate_retirement(before,after,obs,nonce)
