from pathlib import Path
import subprocess,json,hashlib,base64
work=Path('work/w176-build03');config=json.loads((work/'stage-config.json').read_text());root=config['remote_root'];build=config['build_root']
files={'source.tar.gz':work/'source.tar.gz','source-manifest.json':work/'source-manifest.json','build.py':work/'build.py'}
code='import pathlib,subprocess,json,base64,hashlib,gzip,shutil,time,signal,os\nr=pathlib.Path('+repr(root)+');b=pathlib.Path('+repr(build)+')\n'
code+="def expired(_s,_f):raise TimeoutError('artifact stage120s bound')\nsignal.signal(signal.SIGALRM,expired);signal.setitimer(signal.ITIMER_REAL,120)\n"
code+="for n in ['efsd','efs-fuse']:assert subprocess.run(['pgrep','-x',n],capture_output=True).returncode==1,'host occupied: '+n\nassert shutil.disk_usage('/home/mike/efs-artifacts').free>5*1024**3\nassert shutil.disk_usage('/').free>1024**3\nassert int(next(x.split()[1] for x in pathlib.Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')))>200*1024\nassert not r.exists() and not b.exists(),'identity already staged'\nr.mkdir();b.mkdir()\n"
for name,p in files.items():
 v=p.read_bytes();assert hashlib.sha256(v).hexdigest()==config['payloads'][name],name
 code+='p=r/'+repr(name)+';v=base64.b64decode('+repr(base64.b64encode(v).decode())+');assert hashlib.sha256(v).hexdigest()=='+repr(config['payloads'][name])+';p.write_bytes(v)\n'
code+="with gzip.open(r/'source.tar.gz','rb') as inp,(r/'source.tar').open('wb') as out:shutil.copyfileobj(inp,out,1024*1024)\n"
code+='assert hashlib.sha256((r/"source.tar").read_bytes()).hexdigest()=='+repr(config['archive_sha256'])+'\n'
code+="subprocess.run(['tar','-xf',str(r/'source.tar'),'-C',str(b)],check=True,timeout=60)\nm=json.loads((r/'source-manifest.json').read_text())\ndef digest(p):\n h=hashlib.sha256()\n with p.open('rb') as f:\n  for c in iter(lambda:f.read(1024*1024),b''):h.update(c)\n return h.hexdigest()\nbad=[n for n,v in m['regular_files'].items() if not (b/n).is_file() or digest(b/n)!=v['sha256']]\nassert not bad,bad\nfor n,t in m['symlinks'].items():assert (b/n).is_symlink() and os.readlink(b/n)==t,n\nassert not any((b/n).exists() for n in ['efsd','efs-fuse','efs-mgmt'])\n"
code+='(r/"stage-ready.json").write_text(json.dumps('+repr(config)+',indent=2))\nsignal.setitimer(signal.ITIMER_REAL,0)\nprint(json.dumps({"stage_ready":True,"source":'+repr(config['source'])+',"source_files_verified":len(m["regular_files"]),"workload_started":False}))\n'
shell="python3 - <<'S'\n"+code+"S\nexit\n"
p=subprocess.run(['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ConnectionAttempts=1','windows'],input=shell.encode(),capture_output=True,timeout=180)
print(p.stdout.decode(errors='replace'),p.stderr.decode(errors='replace'));p.check_returncode()
