"""Post-supervisor retirement verification. No signals or payload removal.

The outer parent must collect these facts AFTER the supervisor has exited. An
inner process cannot certify its own unit MainPID=0. Missing global visibility
keeps the receipt blocked, even when local process/mount observations are empty.
"""
import copy,re
from pathlib import PurePosixPath
from readiness import check
from campaign_contract import validate_runtime


def validate_retirement(before,after,observations,nonce):
    validate_runtime(before,nonce)
    expected={'unit','invocation','control_group','main_pid','active_state','cgroups'}
    check(type(after) is dict and set(after)==expected,'outer unit receipt schema')
    for key in ('unit','invocation','control_group'):check(after[key]==before[key],'retired unit replaced: '+key)
    check(type(after['main_pid']) is int and after['main_pid']==0,'supervisor still running')
    check(after['active_state'] in ('inactive','failed'),'unit not retired')
    check(type(after['cgroups']) is dict and after['cgroups'],'descendant inventory missing')
    prefix=before['control_group']
    for path,pids in after['cgroups'].items():
        check(type(path) is str and '..' not in PurePosixPath(path).parts and (path==prefix or path.startswith(prefix+'/')),'foreign cgroup receipt')
        check(type(pids) is list and not pids,'remaining descendant')
    check(prefix in after['cgroups'],'parent cgroup absent from inventory')
    fields={'nonce','owner_digest_before','owner_digest_after','root_identity_before','root_identity_after',
            'namespace_inventory_complete','user_inventory_complete','mounts','references','ports_free',
            'allocation_bytes','allocation_complete'}
    check(type(observations) is dict and set(observations)==fields,'retirement observations schema')
    check(observations['nonce']==nonce,'retirement nonce')
    check(type(observations['owner_digest_before']) is str and re.fullmatch('[0-9a-f]{64}',observations['owner_digest_before']),'owner digest encoding')
    root=observations['root_identity_before']
    check(type(root) is list and len(root)==2 and all(type(x) is int and x>=0 for x in root) and root[1]>0,'root identity encoding')
    for kind in ('owner_digest','root_identity'):
        check(observations[kind+'_before'] and observations[kind+'_before']==observations[kind+'_after'],'owner identity changed')
    check(observations['namespace_inventory_complete'] is True and observations['user_inventory_complete'] is True,'global visibility incomplete')
    check(observations['mounts']==[] and observations['references']==[],'remaining mount/reference')
    check(observations['ports_free'] is True and observations['allocation_complete'] is True,'ports/allocation unproved')
    check(type(observations['allocation_bytes']) is int and 0<=observations['allocation_bytes']<=6*1024**3,'allocation bound')
    return {'complete':True,'state':'RETIRED_RETAINED','nonce':nonce,
            'unit':copy.deepcopy(after),'payload_pruned':False,
            'owner_digest':observations['owner_digest_before'],'root_identity':copy.deepcopy(root),
            'cleanup_policy':'retain synthetic payload and all evidence; no deletion authority'}


def finalize(inner,receipt):
    """Combine the inner result with the independently collected outer receipt.
    This consumes a validated receipt, never manufactures one from process exit.
    A clean retirement cannot erase workload, capture or shutdown failure.
    """
    check(type(inner) is dict and type(receipt) is dict,'campaign result schema')
    check(receipt.get('complete') is True and receipt.get('state')=='RETIRED_RETAINED' and
          receipt.get('payload_pruned') is False,'outer retirement required')
    check(receipt.get('nonce')==inner.get('nonce'),'cross-campaign retirement')
    runtime=inner.get('runtime_identity')
    check(type(runtime) is dict and type(receipt.get('unit')) is dict,'runtime binding absent')
    for key in ('unit','invocation','control_group'):
        check(runtime.get(key) and runtime[key]==receipt['unit'].get(key),'retirement runtime binding')
    passed=(inner.get('verdict')=='PENDING_OUTER_RETIREMENT' and inner.get('workload_verdict')=='PASS'
            and inner.get('errors')==[] and inner.get('retirement')=={'pending_outer':True,'descendants_stopped':True})
    return {'verdict':'PASS' if passed else 'FAIL','closure':True,'payload_pruned':False,
            'inner':copy.deepcopy(inner),'retirement':copy.deepcopy(receipt),'natural_reproduction':False}
