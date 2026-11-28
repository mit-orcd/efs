#!/usr/bin/env python3
"""Explicit root parent for one isolated-VM qualification, never soak activation.

Arguments: fresh exported owner root, fixture UID. Root source copy containing
this program must be immutable to that UID. All EFS/build commands run as UID.
The parent only provides a fixed-root cgroup-frozen inventory socket and lease.
"""
import hashlib,json,os,select,signal,socket,subprocess,sys,time
from pathlib import Path
from artifacts import file_hash
from campaign_contract import build_plan,build_peer_plan,build_identity,unit_argv,digest,COMPONENTS
from containment import PinnedRoot
from linux_backend import inventory,process_identity
from privileged_inventory import Broker
from readiness import LIMITS,check
from outer_retirement import collect
from retirement import finalize
from pinned_cleanup import cleanup_stores


def main(root,uid,mode="normal",trace_config=None):
    check(mode in ("normal","interrupt-build","interrupt-client1","cleanup-control","peer-fixture"),"qualification mode")
    root=Path(root);uid=int(uid);nonce=root.name.removeprefix('efs-enomem-')
    check(os.geteuid()==0 and uid>0 and root.name=='efs-enomem-'+nonce,'isolated root qualification parent')
    helper=Path(__file__).resolve().parent
    check(helper.stat().st_uid==0 and not helper.stat().st_mode&0o022,'immutable root helpers required')
    host={'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'pid_namespace':os.readlink('/proc/1/ns/pid')}
    trace=None
    if trace_config:
        from qualification_trace import config,service_argv,move_tracer
        trace=config(trace_config,root,helper)
    control=Path('/run')/('efs-enomem-'+nonce);control.mkdir(mode=0o711)
    (control/'directory-identity.json').write_text(json.dumps(dict(path=str(control),device=control.stat().st_dev,inode=control.stat().st_ino,uid=control.stat().st_uid)))
    infrastructure=['/system.slice/systemd-udevd.service/udev','/system.slice/systemd-userdbd.service']
    def accounting():
        import store_inspection
        usage={}
        paths=[root/component for component in COMPONENTS if (root/component).exists()]
        batch=store_inspection.inspect_stores([*paths,root]);check(batch['ok'],'frozen allocation incomplete')
        usage={component:batch['bytes'].get(str(root/component),0) for component in COMPONENTS}
        whole=batch['bytes'][str(root)];check(whole>=sum(usage.values()),'frozen allocation snapshot changed')
        usage['evidence']+=whole-sum(usage.values())
        if trace:
            trace_bytes=sum(p.stat().st_blocks*512 for parent in (control,Path(trace['trace_directory'])) for p in parent.rglob('*') if p.is_file())
            check(trace_bytes<=256*1024**2,'qualification trace disk bound')
            usage['evidence']+=trace_bytes
        return usage
    endpoint=control/'inventory.sock';broker=Broker(endpoint,root,nonce,uid,host,infrastructure,accounting,diagnostics=bool(trace))
    toolnames={'make':'make','cc':'gcc','python':'python3','fusermount':'fusermount3','systemctl':'systemctl','systemd_run':'systemd-run'}
    tools={k:str(Path('/usr/bin',v).resolve()) for k,v in toolnames.items()}
    tools['supervisor']=str(helper/'supervisor.py')
    plan=build_plan(str(root),[24681,24682,24683],tools)
    if mode=='peer-fixture':plan=build_peer_plan(str(root),[24681,24682,24683],tools)
    with PinnedRoot(root/'source') as pinned:source=pinned.inventory()
    external=set(tools.values())|{str(p) for p in helper.glob('*.py')}
    for name in ('sh','as','ld','ar','pkg-config','git','date','uname','head'):
        external.add(str(Path('/usr/bin',name).resolve()))
    external.add(subprocess.check_output([tools['cc'],'-print-prog-name=cc1'],text=True).strip())
    for path in list(external):
        if Path(path).read_bytes()[:4]!=b'\x7fELF':continue
        result=subprocess.run(['ldd',path],capture_output=True,text=True)
        for token in result.stdout.split():
            if token.startswith('/') and Path(token).is_file():external.add(str(Path(token).resolve()))
    inputs={'source_digest':source['digest'],'required_source_files':sorted(source['files']),
            'external_files':{p:file_hash(p) for p in sorted(external)},'host_identity':host,
            'inventory_socket':str(endpoint),'host_processes':[],'host_infrastructure_cgroups':infrastructure}
    if trace:
        inputs['qualification_trace']={key:trace.get(key) for key in ('backend','phase','campaign_mode','runtime_policy','config_sha256')}
        inputs['external_files'].update({r['resolved']:r['sha256'] for r in trace['external_manifest'].values()})
    inputs['build_digest']=build_identity(plan,inputs)
    manifest=root/'input/manifest.json'
    args=unit_argv(plan,nonce,str(manifest));args[-3:]=[str(helper/'qualification_gate.py'),str(manifest)]
    if trace and trace['backend']=='ptrace':args=service_argv(args,control,uid)
    env=dict(os.environ,XDG_RUNTIME_DIR='/run/user/'+str(uid),DBUS_SESSION_BUS_ADDRESS='unix:path=/run/user/'+str(uid)+'/bus',PYTHONDONTWRITEBYTECODE='1')
    output=control/'inner.jsonl';log=control/'unit.log'
    started=time.monotonic();child=None;pidfd=None;cli_stopped=False
    try:
        with output.open('wb') as out,log.open('wb') as err:
            child=subprocess.Popen(args,stdout=out,stderr=err,env=env,user=uid,group=uid,extra_groups=[])
            # Wait for the admitted unit bootstrap before freezing host baseline.
            unit='efs-diag-'+nonce+'.service'
            def user_command(args):return subprocess.run(['/usr/sbin/runuser','-u','admin','--',*args],env=env,capture_output=True,text=True,timeout=5,check=True)
            end=time.monotonic()+15
            while True:
                pid=int(user_command([tools['systemctl'],'--user','show',unit,'-p','MainPID','--value']).stdout.strip() or '0')
                if pid:break
                check(time.monotonic()<end,'unit bootstrap timeout');time.sleep(.05)
            pidfd=os.pidfd_open(pid)
            if trace and trace['backend']=='ptrace':
                binding=move_tracer(pid,nonce)
                (control/'tracer-binding.json').write_text(json.dumps(binding))
            if trace and trace['backend']=='kernel':
                own=Path('/proc/self/cgroup').read_text().strip().removeprefix('0::')
                unit_group=user_command([tools['systemctl'],'--user','show',unit,'-p','ControlGroup','--value']).stdout.strip()
                bindings=[]
                for group,main_pid in [(own,os.getpid()),(unit_group,pid)]:
                    check(group.endswith('/efs-qual-parent-'+nonce+'.service') or group.endswith('/efs-diag-'+nonce+'.service'),'kernel scope cgroup')
                    bindings.append(dict(ControlGroup=group,MainPID=main_pid,inode=(Path('/sys/fs/cgroup')/group.lstrip('/')).stat().st_ino))
                (control/'kernel-bindings.json').write_text(json.dumps(bindings))
            # Hold systemd-run's bus reference until root has checked the dead
            # unit. Otherwise systemd may garbage-collect its InvocationID.
            os.kill(child.pid,signal.SIGSTOP);cli_stopped=True
            baseline=inventory(root,expected_host=host);check(baseline['closure_proved'],str(baseline['errors']))
            inputs['host_processes']=baseline['processes']
            now=time.time();grant=dict(state='GRANTED_EXCLUSIVE_DIAGNOSTIC_SLOT',identity={'plan_digest':digest(plan),'inputs_digest':digest(inputs)},limits=dict(LIMITS),topology={'nodes':3,'mounts':2,'bind':'127.0.0.1','transport':'tcp'},not_before=now,start_not_after=now+90,nonce=nonce)
            def lease():
                path=root/'input/lease.next';path.write_text(json.dumps(dict(nonce=nonce,grant_digest=digest(grant),allow_write=True,valid_until=time.time()+60)))
                os.chown(path,uid,uid);os.replace(path,root/'input/lease.json')
            lease();temp=root/'input/manifest.next';temp.write_text(json.dumps(dict(plan=plan,grant=grant,inputs=inputs)));os.chown(temp,uid,uid);os.replace(temp,manifest)
            last=time.monotonic();interrupted=False
            while not select.select([pidfd],[],[],0)[0]:
                check(time.monotonic()-started<1245,'outer qualification deadline')
                if time.monotonic()-last>20:
                    lease();last=time.monotonic();print(json.dumps({'state':'running','elapsed':last-started}),flush=True)
                if select.select([broker.socket],[],[],.1)[0]:broker.serve()
                trigger=(mode in ('interrupt-build','cleanup-control') and (root/'logs/build.log').exists() and time.monotonic()-started>5) or (mode=='interrupt-client1' and (root/'evidence/client1-mounted.json').exists())
                if trigger and not interrupted:
                    signal.pidfd_send_signal(pidfd,signal.SIGTERM);interrupted=True
        inner=json.loads(output.read_text().splitlines()[-1]);final={'verdict':'FAIL','inner':inner}
        if inner.get('runtime_identity'):
            import store_inspection
            expected_owner=hashlib.sha256(json.dumps(dict(nonce=nonce,grant_digest=digest(grant),root=broker.identity)).encode()).hexdigest()
            def allocated():
                row=store_inspection.inspect_store(root);check(row['ok'],'outer allocation incomplete');return row['bytes']
            def ports_free():
                sockets=[]
                try:
                    for port in plan['ports']:
                        sock=socket.socket();sockets.append(sock);sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                        sock.bind(('127.0.0.1',port));sock.listen(1)
                    return True
                except OSError:return False
                finally:
                    for sock in sockets:sock.close()
            def outer_run(args,**kwargs):
                return subprocess.run(args,**kwargs,env=env,user=uid,group=uid,extra_groups=[])
            def outer_scan(path,expected_host):
                deadline=time.monotonic()+6
                def clock():
                    check(time.monotonic()<deadline,'outer snapshot deadline');return time.monotonic()
                for attempt in range(3):
                    observation=inventory(path,expected_host=expected_host,clock=clock)
                    if observation['complete']:return observation
                    broker.scan_retries.append(observation['errors'])
                return observation
            def closure(stage,observer_fds=()):
                return collect(plan,inner['runtime_identity'],nonce,expected_owner,broker.identity,host,
                               allocated,ports_free,run=outer_run,scan=outer_scan,observer_fds=observer_fds)
            try:
                receipt=closure('retired');final=finalize(inner,receipt)
                if mode=='cleanup-control':
                    check(inner['events']==['start build'],'cleanup control must not have started EFS')
                    fixture=root/'stores/qualification-file';fixture.write_bytes(b'new synthetic cleanup control\n');os.chown(fixture,uid,uid)
                if final['verdict']=='PASS' or mode=='cleanup-control':
                    final['cleanup']=cleanup_stores(root,nonce,uid,broker.identity,closure,started+1200)
                    final['payload_pruned']=final['cleanup']['payload_pruned']
                    if mode=='cleanup-control':final['cleanup_control']='PASS'
            except Exception as error:final['retirement_error']=str(error);final['verdict']='FAIL'
        final['qualification_mode']=mode;final['scan_retries']=broker.scan_retries;final['scan_timings']=broker.scan_timings;final['resource_samples']=broker.resource_samples;final['scan_profile']=broker.scan_profile
        if mode in ('interrupt-build','interrupt-client1','cleanup-control'):
            final['interruption_control']='PASS' if interrupted and final.get('closure') is True and final['verdict']=='FAIL' and 'supervisor interrupted' in str(inner['errors']) else 'FAIL'
        (control/'result.json').write_text(json.dumps(final,indent=2))
        os.kill(child.pid,signal.SIGCONT);cli_stopped=False;child.wait(timeout=10)
        print(json.dumps({'root':str(root),'parent_control':str(control),'exit':child.returncode,'elapsed':time.monotonic()-started,'result':final,'unit_log':log.read_text()}),flush=True)
        return 0 if final['verdict']=='PASS' or (final.get('interruption_control')=='PASS' and (mode!='cleanup-control' or final.get('cleanup_control')=='PASS')) else 1
    finally:
        broker.close()
        if pidfd is not None:os.close(pidfd)
        if cli_stopped and child and child.poll() is None:os.kill(child.pid,signal.SIGCONT)
        if child and child.poll() is None:
            subprocess.run(['/usr/sbin/runuser','-u','admin','--',tools['systemctl'],'--user','stop','efs-diag-'+nonce+'.service'],env=env,timeout=50,check=True)
            child.wait(timeout=5)


if __name__=='__main__':raise SystemExit(main(*sys.argv[1:]))
