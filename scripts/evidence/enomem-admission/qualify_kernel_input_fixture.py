#!/usr/bin/env python3
"""Explicit disposable-root-VM fixture; no soak access or automatic admission."""
import json,subprocess,time,sys,os,re,hashlib
from pathlib import Path
if os.geteuid()!=0 or len(sys.argv)!=3:raise RuntimeError('root and fixture path/nonce required')
root=Path(sys.argv[1]);nonce=sys.argv[2]
if re.fullmatch('[0-9a-f]{32}',nonce) is None or str(root)!='/var/tmp/efs-kernel-fixture-'+nonce:raise RuntimeError('invalid disposable fixture root')
if root.is_symlink() or root.stat().st_uid!=0 or root.stat().st_mode & 0o022:raise RuntimeError('fixture root ownership/mode')
if any((root/name).exists() for name in ('scratch','events.log','observer.log','before.json')):raise RuntimeError('fixture must be fresh')
# Retain the exact staged controller and all probe inputs before starting units.
source_receipt=json.loads((root/'source-receipt.json').read_text())
required={'kernel_input_trace.py','external_inputs.py','readiness.py','fixture.py','qualify_kernel_input_fixture.py','probe.bt','input'}
if set(source_receipt['files'])!=required or source_receipt['nonce']!=nonce:raise RuntimeError('incomplete or foreign source receipt')
for name,digest in source_receipt['files'].items():
 if Path(name).name!=name:raise RuntimeError('receipt filename')
 path=root/name;st=path.lstat()
 if not path.is_file() or path.is_symlink() or st.st_uid!=0 or st.st_mode&0o022:raise RuntimeError('unsafe staged input')
 if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise RuntimeError('staged input hash mismatch: '+name)
if Path(__file__).resolve()!=root/'qualify_kernel_input_fixture.py':raise RuntimeError('execute captured driver file')
(root/'driver-start-receipt.json').write_text(json.dumps(dict(pid=os.getpid(),driver_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),source=source_receipt)))
scratch=root/'scratch';scratch.mkdir(mode=0o700);os.chown(scratch,1000,1000)
root_fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
try:root_mount=int(dict(line.split(':',1) for line in Path('/proc/self/fdinfo',str(root_fd)).read_text().splitlines())['mnt_id'])
finally:os.close(root_fd)
(root/'environment.json').write_text(json.dumps(dict(kernel=os.uname().release,root_filesystem=dict(device=[os.major(os.stat('/').st_dev),os.minor(os.stat('/').st_dev)],inode=os.stat('/').st_ino,mount_id=root_mount),mount_namespace=os.stat('/proc/self/ns/mnt').st_ino,observer_memory_max=1024**3,observer_cpu_percent=100)))
sys.path.insert(0,str(root));from external_inputs import freeze,verify
before=freeze([root/'input','/usr/bin/python3','/usr/bin/true','/usr/lib/systemd/systemd-executor',*[root/name for name in source_receipt['files']]]);(root/'before.json').write_text(json.dumps(before))
obs='efs-input-observer-'+nonce;out=root/'events.log';err=root/'observer.log';units=[]
subprocess.run(['systemd-run','--unit='+obs,'-p','MemoryMax=1G','-p','CPUQuota=100%','-p','RuntimeMaxSec=90','-p','StandardOutput=append:'+str(out),'-p','StandardError=append:'+str(err),'bpftrace','-q','-B','line',str(root/'probe.bt')],check=True)
env=dict(os.environ,XDG_RUNTIME_DIR='/run/user/1000',DBUS_SESSION_BUS_ADDRESS='unix:path=/run/user/1000/bus')
try:
 end=time.monotonic()+30
 while not out.exists() or 'READY' not in out.read_text():
  if time.monotonic()>end or (err.exists() and err.stat().st_size):raise RuntimeError('observer not ready: '+(err.read_text() if err.exists() else 'timeout'))
  time.sleep(.1)
 env=dict(os.environ,XDG_RUNTIME_DIR='/run/user/1000',DBUS_SESSION_BUS_ADDRESS='unix:path=/run/user/1000/bus')
 # Keep fixture-only cgroups present until anchor identities have been recorded.
 bindings=[]
 for user,name in [(False,'efs-qual-parent-'+nonce),(True,'efs-diag-'+nonce)]:
  cmd=(['runuser','-u','admin','--'] if user else [])+['systemd-run']+(['--user'] if user else [])+['--wait','--pipe','--unit='+name,'-p','RemainAfterExit=yes','-p','MemoryMax=256M','-p','CPUQuota=100%','--setenv=PYTHONDONTWRITEBYTECODE=1','python3',str(root/'fixture.py'),str(root),name]
  # --wait with RemainAfterExit waits for an explicit stop, so poll execution instead.
  cmd.remove('--wait');cmd.remove('--pipe')
  subprocess.run(cmd,env=env,check=True);units.append((user,name))
  prefix=(['runuser','-u','admin','--'] if user else [])+['systemctl']+(['--user'] if user else [])
  end=time.monotonic()+10
  while not (scratch/(name+'.ready')).exists():
   if time.monotonic()>end:raise RuntimeError('fixture startup timeout')
   time.sleep(.05)
  data=subprocess.check_output(prefix+['show',name,'-p','ControlGroup','-p','InvocationID','-p','MainPID'],env=env,text=True)
  binding=dict(line.split('=',1) for line in data.splitlines())
  if not binding['ControlGroup'].endswith('/'+name+'.service'):raise RuntimeError('fixture cgroup missing')
  cg=Path('/sys/fs/cgroup')/binding['ControlGroup'].lstrip('/');binding['inode']=cg.stat().st_ino
  if binding['inode']<=1:raise RuntimeError('fixture cgroup is root')
  bindings.append(binding);(scratch/(name+'.go')).touch()
  end=time.monotonic()+15
  while True:
   data=subprocess.check_output(prefix+['show',name,'-p','SubState','-p','ExecMainStatus','-p','ControlGroup','-p','InvocationID'],env=env,text=True)
   row=dict(line.split('=',1) for line in data.splitlines());
   if row['SubState']=='exited':break
   if time.monotonic()>end:raise RuntimeError('fixture timeout: '+str(row))
   time.sleep(.1)
  if row['ExecMainStatus']!='0':raise RuntimeError('fixture failed '+str(row))
  binding['ExecMainStatus']=row['ExecMainStatus']
 (root/'bindings.json').write_text(json.dumps(bindings));verify(before)
finally:
 metrics=subprocess.run(['systemctl','show',obs,'-p','MemoryPeak','-p','CPUUsageNSec','-p','ControlGroup','-p','InvocationID','-p','Result'],capture_output=True,text=True)
 (root/'observer-metrics.txt').write_text(metrics.stdout+metrics.stderr)
 subprocess.run(['systemctl','kill','--signal=SIGINT',obs],check=False)
 time.sleep(1)
 for user,name in units:
  prefix=(['runuser','-u','admin','--'] if user else [])+['systemctl']+(['--user'] if user else [])
  subprocess.run(prefix+['stop',name],env=env,check=False)
 subprocess.run(['systemctl','stop',obs],check=False)
