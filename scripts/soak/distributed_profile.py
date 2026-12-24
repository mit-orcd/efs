#!/usr/bin/env python3
"""Owned two-minute distributed profile, fixed guards and verified closure."""
import concurrent.futures,json,os,shlex,shutil,subprocess,time,sys
from pathlib import Path
L=Path(sys.argv[1]).resolve()
S=Path(__file__).resolve().parents[2]
M=json.loads((L/'prepared.json').read_text());R=M['remote_root'];HOSTS=M['hosts'];TAG=M['identity'].replace('mac-validation-', 'efs-repairval-', 1)
assert M['identity'].startswith('mac-validation-') and all(c.isalnum() or c=='-' for c in TAG)
assert HOSTS==['efs1','efs2','efs3'] and R=='/data1/efs/evidence/'+M['identity']
IP={'efs1':'192.168.2.11','efs2':'192.168.2.12','efs3':'192.168.2.13'}
PROBE=M.get('probe')
assert PROBE in (None,'symlink-postcreate','symlink-atomic','symlink-replay','symlink-crossgroup','deep-phase')
PORT=M.get('port',19433)
assert PORT in (19433,19434) and (PORT==19433 or PROBE=='deep-phase')
USAGE=(S/'scripts/soak/store_usage.py').read_text()
owned={h:[] for h in HOSTS}
def ssh(h,c,data=None,timeout=30):
 if c.startswith('sudo -n systemctl stop '):
  u=c.split()[-1];assert u in owned[h]
  state=subprocess.run(['ssh',h,'systemctl show '+u+' -p LoadState --value'],capture_output=True,check=True,timeout=15).stdout.decode().strip()
  if state=='not-found':return b''
 p=subprocess.run(['ssh','-o','ConnectTimeout=6','-o','ServerAliveInterval=5','-o','ServerAliveCountMax=1',h,c],input=data,capture_output=True,timeout=timeout)
 if p.returncode:raise RuntimeError(h+': '+p.stderr.decode()[-500:])
 return p.stdout

def put(h,name,data):ssh(h,f'sudo -n -u efs tee {R}/{name} >/dev/null',data)
def write(name,value):
 p=L/name;t=p.with_suffix('.tmp');t.write_text(json.dumps(value,indent=2));os.replace(t,p)
def inspect(h):
 script=USAGE+'\nimport json,shutil,pathlib\nr=pathlib.Path('+repr(R)+')\nd={"free":shutil.disk_usage(r).free,"os_free":shutil.disk_usage("/").free,"mem":int(next(x.split()[1] for x in pathlib.Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable:"))),"store":store_bytes(r/"store")}\nfor n in ("workload/status.json","coverage.json"):\n try:d[n]=json.loads((r/n).read_text())\n except FileNotFoundError:pass\nprint(json.dumps(d))\n'
 try:return json.loads(ssh(h,'sudo -n -u efs python3 -',script.encode()))
 except Exception as e:return {'inspection_error':str(e)}
def guard(end):
 with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:hosts=dict(zip(HOSTS,pool.map(inspect,HOSTS)))
 mac=shutil.disk_usage('/System/Volumes/Data').free
 allow=mac>100*1024**3 and all('inspection_error' not in d and d['free']>5*1024**3 and d['os_free']>1024**3 and d['mem']>200*1024 and d['store']<6*1024**3 for d in hosts.values())
 now=time.time()
 for h in HOSTS[:2]:
  ssh(h,f'sudo -n -u efs python3 {R}/lease_writer.py {R}/lease.json',json.dumps({'valid_until':now+90,'allow_write':allow and now<end}).encode())
 snap={'time':now,'allow_write':allow,'mac_free':mac,'hosts':hosts};write('latest.json',snap);return snap

def unit(h,name,cmd,mem):
 u=TAG+'-'+name;owned[h].append(u);write('owned.json',owned)
 fault_env=''
 if PROBE=='deep-phase' and M.get('diagnostic',True):
  fault_env=' --setenv=EFS_READ_PROF=1' if name=='node' else (' --setenv=EFS_DEEP_PATH_PROF=1' if name.startswith('client-') else '')
 if PROBE in ('symlink-postcreate','symlink-atomic','symlink-replay') and name.startswith('client-'):
  fault_env=(' --setenv=EFS_FAULT_CREATE_RETRY_FILE='+R+'/symlink-replay.refuse') if PROBE=='symlink-replay' else (' --setenv=EFS_FAULT_SYMLINK_CREATE_FILE='+R+'/symlink-create.refuse') if PROBE=='symlink-atomic' else (' --setenv=EFS_FAULT_SYMLINK_TARGET_FILE='+R+'/symlink-target.refuse')
 ssh(h,'sudo -n systemd-run --unit='+u+' --uid=efs --gid=efs -p RuntimeMaxSec=780 -p MemoryMax='+mem+' -p StandardOutput=null --setenv=EFS_TRANSPORT=tcp'+(' --setenv=EFS_RPC_PROF=1 --setenv=EFS_WRITE_PROF=1 --setenv=EFS_BATCH_OBS=1 --setenv=EFS_RAFT_OBS=1' if M.get('diagnostic',True) else '')+fault_env+' /usr/bin/python3 '+R+'/service.py '+R+' '+name+' '+shlex.join(cmd))

def main():
 assert not (L/'run.json').exists(),'already launched: inspect existing run'
 for h in HOSTS:
  ssh(h,f"python3 -c 'import socket;s=socket.socket();s.bind((\"0.0.0.0\",{PORT}));s.close()'")
 assert guard(0)['allow_write'],'guard denied initial startup'
 manifest=dict(M,start=time.time(),duration=120,services_started=True)
 write('run.json',manifest)
 try:
  for i,h in enumerate(HOSTS):
   cmd=[R+'/bin/efsd']+([] if i==0 else ['--join',IP['efs1']+':'+str(PORT),'--listen'])+[IP[h]+':'+str(PORT),R+'/store','--quota','2G','--writers','2','--discovery-port','0']
   if i==0: # K498: the seed founds its cluster once, only without an identity
    ssh(h,shlex.join(['sudo','-n','-u','efs','sh','-c',f'test -e {R}/store/mdraft/identity.bin || {R}/bin/efsd --init-cluster {IP[h]}:{PORT} {R}/store']))
   unit(h,'node',cmd,'512M')
  ready=False
  for attempt in range(30):
   try:
    raw=ssh('efs1',f'sudo -n -u efs {R}/bin/efs-mgmt raft-status {IP["efs1"]}:{PORT}').decode()
    if raw.count('voters=0x7')>=2:ready=True;break
   except RuntimeError:pass
   time.sleep(1)
  assert ready,'cluster did not form'
  for h in HOSTS[:2]:
   for name in ['a','b']:unit(h,'client-'+name,[R+'/bin/efs-fuse',IP[h]+':'+str(PORT),R+'/mount-'+name,'-f'],'250M')
  for attempt in range(30):
   try:mounted=all(ssh(h,f'sudo -n -u efs mountpoint -q {R}/mount-a && sudo -n -u efs mountpoint -q {R}/mount-b')==b'' for h in HOSTS[:2])
   except RuntimeError:mounted=False
   if mounted:break
   time.sleep(1)
  assert mounted,'mount readiness failed'
  start=time.time()+15;end=start+120;manifest.update(start=start,end=end);write('run.json',manifest)
  for h in ([] if PROBE and PROBE!='deep-phase' else HOSTS[:2]):unit(h,'workload',['/usr/bin/python3',R+'/workload.py','run',R+'/mount-a',R+'/mount-b','users-'+h,R+'/workload',str(start),'120'],'250M')
  if PROBE:assert guard(end)['allow_write'],'guard denied probe admission'
  if PROBE=='deep-phase':
   for h in HOSTS:put(h,'run.json',json.dumps(manifest).encode())
  unit('efs1','coverage',['/usr/bin/python3',R+'/coverage.py']+([R,str(start+20)] if PROBE=='deep-phase' else []),'250M')
  while time.time()<end+50:
   snap=guard(end)
   if PROBE and PROBE!='deep-phase' and 'coverage.json' in snap['hosts']['efs1']:break
   time.sleep(15)
  write('final.json',guard(0))
  profile=subprocess.run(['/usr/bin/python3',str(S/'scripts/soak/collect_profile.py'),R]+HOSTS,capture_output=True,check=True,timeout=90)
  write('profile-summary.json',json.loads(profile.stdout))
 finally:
  # Deny new admissions even if startup/validation failed.
  for h in HOSTS[:2]:
   try:ssh(h,f'sudo -n -u efs python3 {R}/lease_writer.py {R}/lease.json',b'{"valid_until":0,"allow_write":false}')
   except Exception:pass
  closure={}
  for h in HOSTS:
   for name in ['coverage','workload']:
    u=TAG+'-'+name
    if u in owned[h]:ssh(h,'sudo -n systemctl stop '+u)
  for h in HOSTS[:2]:
   for name in ['a','b']:
    # Normal unmount only. Failure preserves fixture for intervention.
    ssh(h,f'if sudo -n -u efs mountpoint -q {R}/mount-{name}; then sudo -n -u efs fusermount3 -u {R}/mount-{name}; fi')
  for h in HOSTS:
   for u in reversed(owned[h]):
    if '-client-' in u:
     for attempt in range(10):
      if ssh(h,'systemctl show '+u+' -p ActiveState --value').decode().strip()!='active':break
      time.sleep(1)
    ssh(h,'sudo -n systemctl stop '+u)
   script='import pathlib,json,shutil\nr=pathlib.Path('+repr(R)+')\nassert str(r) not in pathlib.Path("/proc/mounts").read_text()\nfor p in pathlib.Path("/proc").glob("[0-9]*/cmdline"):\n try:b=p.read_bytes()\n except OSError:continue\n assert str(r).encode() not in b, "owned process still live"\nd={"closed":True,"files":{}}\nfor p in r.glob("*.exit"):d["files"][p.name]=p.read_text()[:100]\nfor n in ("coverage.json","diag-deep.json","failure-detail.json","workload/status.json"):\n p=r/n\n if p.exists():d["files"][n]=json.loads(p.read_text())\nd["error_lines"]=[]\nfor p in r.glob("*.log"):\n for line in p.read_text(errors="replace").splitlines():\n  if any(x in line for x in ("RPC-PROF", "test-create-retry:", "write-admission-fail", "symlink-fail", "dcache-pressure", "report-slot-timeout", "report-sync-fail", "outcome=unknown", "UNMOUNT DATA LOSS", "force-discard")):d["error_lines"].append(line[:600])\nd["error_lines"]=d["error_lines"][-64:]\nshutil.rmtree(r/"store")\nfor p in r.glob("*.log"):p.unlink()\nprint(json.dumps(d))\n'
   closure[h]=json.loads(ssh(h,'sudo -n -u efs python3 -',script.encode()))
  write('closure.json',closure)

if __name__=='__main__':main()
