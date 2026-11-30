from pathlib import Path
import subprocess,json,sys,datetime
role=sys.argv[1];assert role=='timed';r='/home/mike/efs-artifacts/windows-final-gate-20261130-3fdce1dd-03'
code='import pathlib,json,time,subprocess\nr=pathlib.Path('+repr(r)+');d={"time":time.time(),"files":{}}\n'
code+="for n in ['stage-ready.json','run.json','latest.json','case-admission.json','diagnostic-result.json','exception.json','controller-state.json','extended/state.json','extended/active-persist.json','extended/persist-units.json','extended/identity.json','extended/identity-result.json','extended/prepare-result.json','extended/verify-result.json']:\n p=r/n\n if p.exists():d['files'][n]=json.loads(p.read_text())\nprint(json.dumps(d))\n"
p=subprocess.run(['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ConnectionAttempts=1','windows'],input=("python3 - <<'C'\n"+code+"C\nexit\n").encode(),capture_output=True,timeout=30,check=True);d=json.loads(p.stdout);out=Path('outputs/w176-composition/gate')/role;out.mkdir(parents=True,exist_ok=True);stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');(out/('observation-'+stamp+'.json')).write_text(json.dumps(d,indent=2)+'\n')
for n,v in d['files'].items():(out/n.replace('/','-')).write_text(json.dumps(v,indent=2)+'\n')
print(json.dumps({'time':d['time'],'result':d['files'].get('diagnostic-result.json'),'extended':d['files'].get('extended/state.json'),'latest':d['files'].get('latest.json')},indent=2))
