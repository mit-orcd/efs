from pathlib import Path
import sys,subprocess,json,base64,hashlib
role=sys.argv[1];assert role=='timed';identity='windows-final-gate-20261130-3fdce1dd-03';root='/home/mike/efs-artifacts/'+identity;build='/tmp/efs-'+identity+'-build';prefix='/tmp/efs-win-finalgate-3fdc-03-'
code='import pathlib,subprocess,json,time,os,io,tarfile,base64,hashlib\nr=pathlib.Path('+repr(root)+');build='+repr(build)+';prefix='+repr(prefix)+'\n'
code+='''assert (r/'diagnostic-result.json').exists(),'not terminal'
m=json.loads((r/'run.json').read_text());report={'time':time.time(),'processes':[],'mounts':[],'units':{},'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()}
mounts=set()
for p in pathlib.Path('/proc').glob('[0-9]*'):
 try:
  exe=os.readlink(p/'exe');cmd=(p/'cmdline').read_bytes().decode(errors='replace');cwd=os.readlink(p/'cwd')
  if str(r) in exe or str(r) in cmd or build in exe or cwd.startswith((str(r),build,prefix)):
   if int(p.name)!=os.getpid():report['processes'].append({'pid':int(p.name),'exe':exe,'cmdline':cmd[:1600],'cwd':cwd})
  for line in (p/'mountinfo').read_text().splitlines():
   if str(r) in line or prefix in line:mounts.add(line)
 except OSError:pass
report['mounts']=sorted(mounts)
units=dict(m['units']);scopes=dict(m.get('unit_scopes',{}));units['controller']=m['unit_prefix']+'controller';scopes['controller']='user'
if (r/'extended/persist-units.json').exists():
 for u in json.loads((r/'extended/persist-units.json').read_text()):units[u]=u;scopes[u]='system'
for n,u in units.items():
 ctl=['systemctl'] if scopes.get(n)=='system' else ['runuser','-u','mike','--','env','XDG_RUNTIME_DIR=/run/user/1000','systemctl','--user']
 p=subprocess.run(ctl+['show',u,'-p','LoadState','-p','ActiveState','-p','Result','-p','ExecMainStatus','-p','MainPID','-p','ControlGroup','-p','MemoryPeak','-p','MemoryMax'],capture_output=True,text=True,timeout=10)
 info=dict(x.split('=',1) for x in p.stdout.splitlines() if '=' in x);cg=pathlib.Path('/sys/fs/cgroup')/info.get('ControlGroup','').lstrip('/')
 for f in ['cgroup.procs','memory.events','memory.peak']:
  if info.get('ControlGroup') and (cg/f).exists():info[f]=(cg/f).read_text()
 report['units'][n]=info
report['resource_closed']=not report['processes'] and not report['mounts'] and all(x.get('MainPID')=='0' and x.get('ActiveState') in ['inactive','failed'] and not x.get('cgroup.procs','').strip() for x in report['units'].values())
(r/'independent-closure.json').write_text(json.dumps(report,indent=2))
buf=io.BytesIO();total=0;inventory=[]
with tarfile.open(fileobj=buf,mode='w:gz') as t:
 for p in sorted(r.rglob('*')):
  rel=p.relative_to(r)
  if any(x in rel.parts for x in ['store','mount-a','mount-b','__pycache__']):continue
  if p.is_file() and not p.is_symlink() and p.suffix in ['.json','.txt','.log','.exit','.py','.sh','.tsv','.bin'] and p.stat().st_size<10*1024*1024:
   total+=p.stat().st_size;assert total<64*1024*1024,'compact receipt bound exceeded'
   v=p.read_bytes();inventory.append({'path':str(rel),'bytes':len(v),'sha256':hashlib.sha256(v).hexdigest()});t.add(p,arcname=str(rel),recursive=False)
print(json.dumps({'bundle':base64.b64encode(buf.getvalue()).decode(),'closure':report,'inventory':inventory}))
'''
p=subprocess.run(['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ConnectionAttempts=1','windows'],input=("sudo -n python3 - <<'C'\n"+code+"C\nexit\n").encode(),capture_output=True,timeout=60,check=True);d=json.loads(p.stdout);v=base64.b64decode(d.pop('bundle'));out=Path('outputs/w176-composition/gate')/role;out.mkdir(parents=True,exist_ok=True);f=out/'terminal-evidence.tar.gz';assert not f.exists(),'already collected';f.write_bytes(v);(out/'terminal-evidence.sha256').write_text(hashlib.sha256(v).hexdigest()+'  '+f.name+'\n');(out/'independent-closure.json').write_text(json.dumps(d['closure'],indent=2)+'\n');(out/'evidence-inventory.json').write_text(json.dumps(d['inventory'],indent=2)+'\n');print(json.dumps(d['closure'],indent=2));assert d['closure']['resource_closed']
