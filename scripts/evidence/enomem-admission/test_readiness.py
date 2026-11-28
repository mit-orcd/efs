from pathlib import Path
import copy,tempfile
from readiness import *

def observation(phase):
    roles={'supervisor','build'} if phase=='build' else set(CHILDREN)-{'build'}
    return dict(nonce='owner1',phase=phase,inventory_complete=True,foreign_work=False,limits=dict(LIMITS),allocated_bytes=100,
        allocation_components=['input','source','build','stores','logs','evidence'],parent_cgroup='/owned/job1',
        children={n:dict(cgroup='/owned/job1/'+n,nonce='owner1',memory_bytes=CHILDREN[n],all_processes_inside=True) for n in roles},
        mount_count=2 if phase=='workload' else 0,tcp_nodes=3 if phase=='workload' else 0,transport='tcp',bind='127.0.0.1')

def refuses(fn):
    try:fn()
    except Refused:return
    raise AssertionError('unsafe observation accepted')
for phase in ('build','workload'):
    row=observation(phase);assert validate_observation(row,'owner1',phase)
    for key,value in [('nonce','other'),('inventory_complete',False),('foreign_work',True),('allocated_bytes',6*GIB+1),('allocation_components',['stores']),('mount_count',1),('transport','rdma')]:
        bad=copy.deepcopy(row);bad[key]=value;refuses(lambda:validate_observation(bad,'owner1',phase))
    bad=copy.deepcopy(row);bad['limits']['memory_bytes']=2*GIB;refuses(lambda:validate_observation(bad,'owner1',phase))
    bad=copy.deepcopy(row);bad['children']['supervisor']['cgroup']='/foreign';refuses(lambda:validate_observation(bad,'owner1',phase))
row=observation('workload');row['children']['client2']['memory_bytes']=512*1024**2
refuses(lambda:validate_observation(row,'owner1','workload'))
receipt=dict(nonce='owner1',owner_lock_inode=[1,2],root_inode=[1,3],unit_id='owned.service',invocation_id='abc',parent_cgroup='/owned/job1',inventory_complete=True,main_pid_zero=True,cgroups_empty=True,all_namespace_mounts_absent=True,all_user_references_absent=True,ports_free=True)
assert validate_retirement(receipt,receipt,'owner1')
for key in ('owner_lock_inode','root_inode','unit_id','invocation_id','parent_cgroup'):
    changed=copy.deepcopy(receipt);changed[key]='replacement';refuses(lambda:validate_retirement(receipt,changed,'owner1'))
for key in ('inventory_complete','main_pid_zero','cgroups_empty','all_namespace_mounts_absent','all_user_references_absent','ports_free'):
    changed=copy.deepcopy(receipt);changed[key]=False;refuses(lambda:validate_retirement(receipt,changed,'owner1'))
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);(p/'helper').write_text('one');a=identity(p,['helper']);(p/'helper').write_text('two');assert identity(p,['helper'])!=a
    (p/'link').symlink_to(p/'helper');refuses(lambda:identity(p,['link']))
    refuses(lambda:identity(p,['../escape']));refuses(lambda:identity(p,['helper','helper']))
assert readiness()['execution_enabled'] is False
assert readiness()['state']=='ADMISSION_REQUIRED'
assert readiness()['qualified_evidence']['root_vm_workload_inventory_retirement_cleanup']['verdict']=='PASS'
print('PASS: local contract controls; build/workload hierarchy, aggregate/child bounds, helper identity, retirement replacement/loss refusals; this test does not run the real backend')
