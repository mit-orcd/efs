#!/usr/bin/env python3
"""Local-only readiness contract. No subprocesses, network, signals or deletion.
Validates recorded observations; it neither collects them nor authorizes a run.
Linux backend and lifecycle receipts remain required even when controls pass.
"""
from pathlib import Path,PurePosixPath
import hashlib,json

GIB=1024**3
LIMITS={'memory_bytes':3*GIB,'cpu_percent':200,'allocated_bytes':6*GIB,'runtime_seconds':1200}
CHILDREN={'supervisor':None,'build':None,'node1':512*1024**2,'node2':512*1024**2,'node3':512*1024**2,'client1':250*1024**2,'client2':250*1024**2,'workload':None}
class Refused(ValueError):pass

def check(ok,reason):
    if not ok:raise Refused(reason)

def identity(root,helpers):
    """Every helper is named explicitly; resolve/link escape is never adopted."""
    root=Path(root).resolve();rows={}
    check(bool(helpers) and len(set(helpers))==len(helpers),'duplicate/empty helper manifest')
    for name in helpers:
        p=PurePosixPath(name)
        check(not p.is_absolute() and '..' not in p.parts,'helper escape')
        path=root/name
        check(path.resolve().is_relative_to(root) and not any(x.is_symlink() for x in (path,*path.parents) if x!=root),'helper symlink')
        check(path.is_file(),'helper missing')
        rows[name]=hashlib.sha256(path.read_bytes()).hexdigest()
    return {'files':rows,'sha256':hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()}

def validate_observation(row,nonce,phase):
    check(phase in ('build','workload'),'unknown phase')
    check(row.get('nonce')==nonce and row.get('phase')==phase,'owner/phase mismatch')
    check(row.get('inventory_complete') is True,'incomplete all-user/all-namespace inventory')
    check(row.get('foreign_work') is False,'foreign work or unknown inventory')
    check(row.get('limits')==LIMITS,'aggregate limits differ')
    check(type(row.get('allocated_bytes')) is int and 0<=row['allocated_bytes']<=LIMITS['allocated_bytes'],'scratch usage')
    check(row.get('allocation_components')==['input','source','build','stores','logs','evidence'],'incomplete build/input accounting')
    parent=PurePosixPath(row.get('parent_cgroup',''))
    check(parent.is_absolute() and '..' not in parent.parts and parent!=PurePosixPath('/'),'parent cgroup invalid')
    children=row.get('children',{})
    expected={'supervisor','build'} if phase=='build' else set(CHILDREN)-{'build'}
    check(set(children)==expected,'missing/extra child role')
    paths=set()
    for name,child in children.items():
        p=PurePosixPath(child.get('cgroup',''))
        check('..' not in p.parts and p.is_relative_to(parent) and p!=parent and p not in paths,'child escapes/reuses parent')
        paths.add(p)
        check(child.get('nonce')==nonce,'child owner mismatch')
        check(child.get('memory_bytes')==CHILDREN[name],'child memory limit differs')
        check(child.get('all_processes_inside') is True,'escaped/unknown descendant')
    check(row.get('mount_count')==(2 if phase=='workload' else 0),'mount count')
    check(row.get('tcp_nodes')==(3 if phase=='workload' else 0),'node count')
    check(row.get('transport')=='tcp' and row.get('bind')=='127.0.0.1','transport mismatch')
    return True

def validate_retirement(before,after,nonce):
    """No pruning is implemented: even a valid receipt confers no authority.
    Two snapshots detect replacement between retirement and proposed cleanup.
    A future backend must additionally hold pinned identity through deletion.
    """
    fields=('owner_lock_inode','root_inode','unit_id','invocation_id','parent_cgroup')
    for row in (before,after):
        check(row.get('nonce')==nonce,'retirement owner changed')
        check(all(row.get(f) for f in fields),'retirement identity missing')
        check(row.get('inventory_complete') is True,'retirement inventory incomplete')
        for f in ('main_pid_zero','cgroups_empty','all_namespace_mounts_absent','all_user_references_absent','ports_free'):
            check(row.get(f) is True,'retirement not proved: '+f)
    check(all(before[f]==after[f] for f in fields),'retirement identity replaced')
    return True

def readiness():
    return {'state':'ADMISSION_REQUIRED','execution_enabled':False,
        'qualified_evidence':{
            'root_vm_workload_inventory_retirement_cleanup':{
                'source':'ba8c1ce2bd66d9805c7e77b10e444996e39cbaef',
                'report':'results/soak/scanner-root-vm-20261127.md','verdict':'PASS'}},
        'gaps':[
            'fresh exact source/input manifest, host/resource admission and write lease required for each execution',
            'complete external build/runtime input identity requires independent qualification',
            'evidence applies only to its recorded source, environment and tested controls'],
        'separate_investigations':['original soak ENOMEM cause','EBUSY producer hookup']}
if __name__=='__main__':print(json.dumps(readiness(),indent=2))
