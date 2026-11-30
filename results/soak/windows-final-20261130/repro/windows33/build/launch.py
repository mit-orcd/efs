from pathlib import Path
import subprocess,json
c=json.loads(Path('work/w176-build03/stage-config.json').read_text())
code='import pathlib,subprocess,json,hashlib\nr=pathlib.Path('+repr(c['remote_root'])+')\n'
code+='assert json.loads((r/"stage-ready.json").read_text())["source"]=='+repr(c['source'])+'\n'
code+='assert hashlib.sha256((r/"build.py").read_bytes()).hexdigest()=='+repr(c['payloads']['build.py'])+'\n'
code+="assert not (r/'build-state.json').exists(),'build already attempted'\nfor n in ['efsd','efs-fuse']:assert subprocess.run(['pgrep','-x',n],capture_output=True).returncode==1\n"
unit=c['build_unit']
code+='q=subprocess.run(["systemctl","--user","show",'+repr(unit)+',"-p","LoadState","--value"],capture_output=True,text=True);assert q.stdout.strip()=="not-found",q.stdout\n'
code+='subprocess.run(["systemd-run","--user","--unit="+'+repr(unit)+',"-p","MemoryMax=2G","-p","RuntimeMaxSec=2100","-p","TimeoutStopSec=30","-p","Restart=no","-p","KillMode=control-group","/usr/bin/python3",str(r/"build.py")],check=True,timeout=15)\n'
p=subprocess.run(['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ConnectionAttempts=1','windows'],input=("python3 - <<'L'\n"+code+"L\nexit\n").encode(),capture_output=True,timeout=30)
print(p.stdout.decode(errors='replace'),p.stderr.decode(errors='replace'));p.check_returncode()
