#!/usr/bin/env python3
"""Bounded disposable-VM input qualification controller; never starts a soak.

Runs one exported launcher campaign. Discovery records unknown file objects;
a separate acceptance run requires a candidate frozen before both roots start.
"""
import hashlib,json,os,re,subprocess,sys,time
from pathlib import Path
from external_inputs import freeze,verify,inode_catalog
from kernel_input_trace import program,parse,assess
from readiness import check


def main(root,helper,trace,phase):
    root,helper,trace=map(Path,(root,helper,trace));nonce=root.name.removeprefix('efs-enomem-')
    check(os.geteuid()==0 and re.fullmatch('[0-9a-f]{32}',nonce),'root/nonce')
    check(str(root)=='/var/tmp/efs-enomem-'+nonce and str(helper)=='/var/tmp/efs-launcher-control-'+nonce and str(trace)=='/var/tmp/efs-input-trace-'+nonce,'isolated paths')
    check(phase in ('discovery','verify','peer-fixture'),'phase')
    generated_control=Path('/run')/('efs-enomem-'+nonce)
    check(not generated_control.exists() and not generated_control.is_symlink(),'control output tree must be absent before launch')
    for p in (helper,trace):check(not p.is_symlink() and p.stat().st_uid==0 and not p.stat().st_mode&0o022,'root-owned control directory')
    check(not (trace/'prelaunch.json').exists(),'fresh trace directory')
    own_group=Path('/proc/self/cgroup').read_text().strip().removeprefix('0::')
    check(own_group=='/system.slice/efs-input-controller-'+nonce+'.service','bounded controller unit required')
    own_cgroup=Path('/sys/fs/cgroup')/own_group.lstrip('/')
    check((own_cgroup/'memory.max').read_text().strip()==str(1024**3),'controller memory limit')
    quota,period=map(int,(own_cgroup/'cpu.max').read_text().split());check(quota==period,'controller CPU limit')
    check((own_cgroup/'memory.swap.max').read_text().strip()=='0','controller swap limit')
    memory=dict(line.split(':',1) for line in Path('/proc/meminfo').read_text().splitlines())
    available=int(memory['MemAvailable'].split()[0])*1024
    fs=os.statvfs(root);free=fs.f_bavail*fs.f_frsize
    declared=3*1024**3+512*1024**2+2*1024**3
    check(available>=declared+512*1024**2,'insufficient RAM headroom for all four envelopes')
    check(free>=6*1024**3+256*1024**2,'insufficient disk headroom')
    (trace/'resource-preflight.json').write_text(json.dumps(dict(available_memory=available,declared_memory=declared,reserve_memory=512*1024**2,free_disk=free)))
    receipt=json.loads((trace/'source-receipt.json').read_text())
    for name,digest in receipt['files'].items():
        p=helper/name;check(Path(name).name==name and p.is_file() and not p.is_symlink(),'staged file')
        check(hashlib.sha256(p.read_bytes()).hexdigest()==digest,'staged file hash '+name)
    policy=dict(name='systemd-live-launch-control-v1',executor='/usr/lib/systemd/systemd-executor')
    (trace/'probe.bt').write_text(program(nonce))
    (trace/'driver-start-receipt.json').write_text(json.dumps(dict(source=receipt,driver_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),policy=policy)))
    # The root-filesystem census prevents old external inodes linked into the
    # owner tree from being misclassified as generated campaign files.
    catalog=inode_catalog();(trace/'inode-catalog.json').write_text(json.dumps(catalog))
    paths=set(json.loads((trace/'candidate-paths.json').read_text()))
    paths.update(str(p) for p in helper.glob('*.py'))
    paths.update(str(p) for p in (root/'source').rglob('*') if p.is_file())
    paths.update(['/usr/bin/python3',policy['executor']])
    # Profile modules are fixed persistent inputs, loaded before manifest freeze.
    import cProfile,profile,_lsprof,importlib.util
    for module in (cProfile,profile,_lsprof):
        path=Path(module.__file__);paths.add(str(path))
        if path.suffix=='.py':
            cache=Path(importlib.util.cache_from_source(str(path)))
            if cache.exists():paths.add(str(cache))
    inputs=freeze(paths)
    config=dict(root=str(root),helper=str(helper),trace_directory=str(trace),phase='verify' if phase=='verify' else 'discovery',campaign_mode='peer-fixture' if phase=='peer-fixture' else 'normal',backend='kernel',external_manifest=inputs,runtime_policy=policy,generated_control=dict(path=str(generated_control),fresh_before_launch=True,uid=0))
    (trace/'config.json').write_text(json.dumps(config));(trace/'config.json').chmod(0o600)
    # Keep the outer manifest separate from the config to avoid a self-hash.
    inputs.update(freeze([trace/'config.json',trace/'probe.bt',trace/'candidate-paths.json']))
    root_fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
    try:root_mount=int(dict(line.split(':',1) for line in Path('/proc/self/fdinfo',str(root_fd)).read_text().splitlines())['mnt_id'])
    finally:os.close(root_fd)
    pre=dict(cpu_count=os.cpu_count(),cpu_affinity=sorted(os.sched_getaffinity(0)),policy=policy,manifest=inputs,prelaunch_devices=sorted({line.split()[2] for line in Path('/proc/self/mountinfo').read_text().splitlines()}),root_filesystem=dict(device=[os.major(os.stat('/').st_dev),os.minor(os.stat('/').st_dev)],inode=os.stat('/').st_ino,mount_id=root_mount),mount_namespace=os.stat('/proc/self/ns/mnt').st_ino,
             source=receipt,observer=dict(memory_max=1024**3,cpu_percent=100,runtime_seconds=1350,trace_bytes_max=256*1024**2),
             controller=dict(memory_max=1024**3,cpu_percent=100,runtime_seconds=1500),
             trace_disk_enforcement='checkpoint/postrun refusal, not a continuous write cap',
             total_memory_envelopes=3*1024**3+512*1024**2+2*1024**3)
    (trace/'prelaunch.json').write_text(json.dumps(pre))
    obs='efs-input-observer-'+nonce;out=trace/'events.log';err=trace/'observer.log'
    subprocess.run(['systemd-run','--unit='+obs,'-p','MemoryMax=1G','-p','MemorySwapMax=0','-p','CPUQuota=100%','-p','RuntimeMaxSec=1350','-p','StandardOutput=append:'+str(out),'-p','StandardError=append:'+str(err),'bpftrace','-q','-B','line',str(trace/'probe.bt')],check=True)
    campaign_rc=None
    try:
        end=time.monotonic()+30
        while not out.exists() or 'READY' not in out.read_text():
            check(time.monotonic()<end and (not err.exists() or not err.stat().st_size),'observer readiness');time.sleep(.1)
        observer_properties=subprocess.check_output(['systemctl','show',obs,'-p','ControlGroup','-p','MainPID','-p','MemoryMax','-p','MemorySwapMax','-p','CPUQuotaPerSecUSec','-p','RuntimeMaxUSec','-p','InvocationID'],text=True)
        (trace/'observer-properties.txt').write_text(observer_properties)
        props=dict(line.split('=',1) for line in observer_properties.splitlines())
        check(props['MemoryMax']==str(1024**3) and props['MemorySwapMax']=='0' and props['CPUQuotaPerSecUSec']=='1s','observer limits')
        command=['systemd-run','--wait','--pipe','--unit=efs-qual-parent-'+nonce,'-p','RuntimeMaxSec=1300','-p','MemoryMax=512M','-p','CPUQuota=100%','--setenv=PYTHONDONTWRITEBYTECODE=1','python3',str(helper/'qualify_campaign.py'),str(root),'1000',config['campaign_mode'],str(trace/'config.json')]
        (trace/'campaign-command.json').write_text(json.dumps(command))
        with (trace/'campaign.log').open('wb') as log:
            campaign_rc=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=1320).returncode
    finally:
        metrics=subprocess.run(['systemctl','show',obs,'-p','MemoryPeak','-p','CPUUsageNSec','-p','ControlGroup','-p','InvocationID','-p','Result'],capture_output=True,text=True)
        (trace/'observer-metrics.txt').write_text(metrics.stdout+metrics.stderr)
        subprocess.run(['systemctl','kill','--signal=SIGINT',obs],check=False)
        end=time.monotonic()+10
        while time.monotonic()<end and (not out.exists() or 'DONE' not in out.read_text()):time.sleep(.1)
        subprocess.run(['systemctl','stop',obs],check=False)
    result=dict(campaign_rc=campaign_rc,policy=policy,verdict='REFUSED')
    try:
        verify(inputs)
        check(sum(p.stat().st_blocks*512 for p in trace.rglob('*') if p.is_file())<=256*1024**2,'trace disk bound')
        events=parse(out.read_text(),err.read_text())
        bindings=json.loads((Path('/run')/('efs-enomem-'+nonce)/'kernel-bindings.json').read_text())
        control_identity=json.loads((generated_control/'directory-identity.json').read_text())
        control_stat=generated_control.lstat()
        check(control_identity==dict(path=str(generated_control),device=control_stat.st_dev,inode=control_stat.st_ino,uid=0) and control_stat.st_uid==0,'generated control root identity')
        (trace/'generated-control-identity.json').write_text(json.dumps(control_identity))
        launch_manifest=json.loads((root/'input/manifest.json').read_text())
        from peer_view_inputs import CONTRACT
        source_contract={name:inputs[str(root/'source'/name)]['sha256'] for name in CONTRACT}
        peer_proof=dict(producer_observations=json.loads((generated_control/'producer-observations.json').read_text()),source_contract=source_contract,plan=launch_manifest['plan'],inputs=launch_manifest['inputs'],nonce=nonce,cluster=json.loads((root/'evidence/cluster-identity.json').read_text()),fresh_stores=json.loads((root/'evidence/fresh-stores.json').read_text()),views=[json.loads((root/'evidence'/(name+'-mounted.json')).read_text()) for name in ('client1','client2')],prelaunch_devices=pre['prelaunch_devices'],owner_anchor=next(b['inode'] for b in bindings if '/efs-diag-' in b['ControlGroup']))
        (trace/'peer-proof.json').write_text(json.dumps(peer_proof))
        result.update(assess(events,bindings,inputs,pre['mount_namespace'],[str(root),str(generated_control)],accepted=phase=='verify',preexisting_external=catalog['files'],runtime_policy=policy,root_filesystem=pre['root_filesystem'],peer_views=peer_proof))
        # Add names for OPEN/MMAP-only objects by exact prelaunch inode identity.
        candidate=set(result['candidates'])
        for key in result['unresolved']:
            candidate.update(catalog['files'].get(':'.join(map(str,key)),[]))
        (trace/'next-candidate-paths.json').write_text(json.dumps(sorted(candidate)))
        result['event_count']=len(events)
        if campaign_rc:result['verdict']='FAIL'
    except Exception as error:result['error']=type(error).__name__+': '+str(error)
    (trace/'controller-metrics.json').write_text(json.dumps({name:(own_cgroup/name).read_text() for name in ('memory.peak','cpu.stat','memory.max','cpu.max','memory.swap.max')}))
    (trace/'assessment.json').write_text(json.dumps(result,indent=2))
    print(json.dumps({k:v for k,v in result.items() if k not in ('trusted_runtime','candidates','unresolved')},indent=2),flush=True)
    return 0 if result['verdict'] in ('PASS','DISCOVERY_ONLY') else 1


if __name__=='__main__':raise SystemExit(main(*sys.argv[1:]))
