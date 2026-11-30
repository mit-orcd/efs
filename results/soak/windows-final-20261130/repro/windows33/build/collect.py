from pathlib import Path
import subprocess,json,datetime
r='/home/mike/efs-artifacts/windows-final-build-20261130-3fdce1dd-03';unit='efs-win-final-3fdc-03-build'
code='import pathlib,subprocess,json,time,hashlib\nr=pathlib.Path('+repr(r)+');d={"collected_at":time.time(),"root":str(r),"files":{}}\n'
for n in ['stage-ready.json','build-state.json','build-command.json','build-result.json','build-failure.json','build.exit','make.exit','binary-sha256.txt','binary-versions.json','source-integrity-after-build.json']:
 code+='p=r/'+repr(n)+'\nif p.exists():d["files"]['+repr(n)+']=p.read_text()\n'
code+='p=subprocess.run(["systemctl","--user","show",'+repr(unit)+',"-p","LoadState","-p","ActiveState","-p","Result","-p","ExecMainStatus","-p","MainPID","-p","ControlGroup","-p","MemoryMax","-p","MemoryPeak","-p","RuntimeMaxUSec"],capture_output=True,text=True,timeout=10)\nd["unit"]=dict(x.split("=",1) for x in p.stdout.splitlines() if "=" in x)\n'
code+='''cg=d['unit'].get('ControlGroup','')
if cg:
 for n in ['memory.max','memory.peak','memory.events','cgroup.procs','cpu.stat']:
  p=pathlib.Path('/sys/fs/cgroup')/cg.lstrip('/')/n
  if p.exists():d[n]=p.read_text()
p=r/'build.log'
if p.exists():
 with p.open('rb') as f:
  f.seek(max(0,p.stat().st_size-16000));d['build.log.tail']=f.read().decode(errors='replace')
 if (r/'build.exit').exists() and p.stat().st_size<=4*1024*1024:d['build.log']=p.read_text()
print(json.dumps(d))
'''
p=subprocess.run(['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ConnectionAttempts=1','windows'],input=("python3 - <<'C'\n"+code+"C\nexit\n").encode(),capture_output=True,timeout=30,check=True);d=json.loads(p.stdout);out=Path('outputs/w176-composition/build');stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');(out/('observation-'+stamp+'.json')).write_text(json.dumps(d,indent=2)+'\n')
for n in ['build-result.json','build-state.json','binary-sha256.txt','binary-versions.json']:
 if n in d['files']:(out/n).write_text(d['files'][n])
print('unit',d['unit']);print('state',d['files'].get('build-state.json'));print('exits',{n:v.strip() for n,v in d['files'].items() if n.endswith('.exit')});print('tail',d.get('build.log.tail','')[-1400:])
