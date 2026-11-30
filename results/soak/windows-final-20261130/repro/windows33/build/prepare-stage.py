from pathlib import Path
import hashlib,json,base64
work=Path('work/w176-build03');out=Path('outputs/w176-composition/build');pin='3fdce1ddb9d44f0496484e509d740a6465beddcd';tree='846582446d311ead86d51066127ab95833c5f4a7';identity='windows-final-build-20261130-3fdce1dd-03';r='/home/mike/efs-artifacts/'+identity;b='/tmp/efs-'+identity+'-build';unit='efs-win-final-3fdc-03-build';verification=json.loads((out/'archive-verification.json').read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
files={'source.tar.gz':work/'source.tar.gz','source-manifest.json':work/'source-manifest.json','build.py':work/'build.py'}
config={'source':pin,'tree':tree,'identity':identity,'remote_root':r,'build_root':b,'build_unit':unit,'archive_sha256':verification['archive_sha256'],'transport_gzip_sha256':verification['transport_gzip_sha256'],'payloads':{n:sha(p) for n,p in files.items()}}
(work/'stage-config.json').write_text(json.dumps(config,indent=2)+'\n')
# Runtime data is read from these checked files, not embedded into this reviewable script.
stage='''from pathlib import Path
import subprocess,json,hashlib,base64
work=Path('work/w176-build03');config=json.loads((work/'stage-config.json').read_text());root=config['remote_root'];build=config['build_root']
files={'source.tar.gz':work/'source.tar.gz','source-manifest.json':work/'source-manifest.json','build.py':work/'build.py'}
code='import pathlib,subprocess,json,base64,hashlib,gzip,shutil,time,signal,os\\nr=pathlib.Path('+repr(root)+');b=pathlib.Path('+repr(build)+')\\n'
code+=\"def expired(_s,_f):raise TimeoutError('artifact stage120s bound')\\nsignal.signal(signal.SIGALRM,expired);signal.setitimer(signal.ITIMER_REAL,120)\\n\"
code+=\"for n in ['efsd','efs-fuse']:assert subprocess.run(['pgrep','-x',n],capture_output=True).returncode==1,'host occupied: '+n\\nassert shutil.disk_usage('/home/mike/efs-artifacts').free>5*1024**3\\nassert shutil.disk_usage('/').free>1024**3\\nassert int(next(x.split()[1] for x in pathlib.Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')))>200*1024\\nassert not r.exists() and not b.exists(),'identity already staged'\\nr.mkdir();b.mkdir()\\n\"
for name,p in files.items():
 v=p.read_bytes();assert hashlib.sha256(v).hexdigest()==config['payloads'][name],name
 code+='p=r/'+repr(name)+';v=base64.b64decode('+repr(base64.b64encode(v).decode())+');assert hashlib.sha256(v).hexdigest()=='+repr(config['payloads'][name])+';p.write_bytes(v)\\n'
code+=\"with gzip.open(r/'source.tar.gz','rb') as inp,(r/'source.tar').open('wb') as out:shutil.copyfileobj(inp,out,1024*1024)\\n\"
code+='assert hashlib.sha256((r/\"source.tar\").read_bytes()).hexdigest()=='+repr(config['archive_sha256'])+'\\n'
code+=\"subprocess.run(['tar','-xf',str(r/'source.tar'),'-C',str(b)],check=True,timeout=60)\\nm=json.loads((r/'source-manifest.json').read_text())\\ndef digest(p):\\n h=hashlib.sha256()\\n with p.open('rb') as f:\\n  for c in iter(lambda:f.read(1024*1024),b''):h.update(c)\\n return h.hexdigest()\\nbad=[n for n,v in m['regular_files'].items() if not (b/n).is_file() or digest(b/n)!=v['sha256']]\\nassert not bad,bad\\nfor n,t in m['symlinks'].items():assert (b/n).is_symlink() and os.readlink(b/n)==t,n\\nassert not any((b/n).exists() for n in ['efsd','efs-fuse','efs-mgmt'])\\n\"
code+='(r/\"stage-ready.json\").write_text(json.dumps('+repr(config)+',indent=2))\\nsignal.setitimer(signal.ITIMER_REAL,0)\\nprint(json.dumps({\"stage_ready\":True,\"source\":'+repr(config['source'])+',\"source_files_verified\":len(m[\"regular_files\"]),\"workload_started\":False}))\\n'
shell="python3 - <<'S'\\n"+code+"S\\nexit\\n"
p=subprocess.run(['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ConnectionAttempts=1','windows'],input=shell.encode(),capture_output=True,timeout=180)
print(p.stdout.decode(errors='replace'),p.stderr.decode(errors='replace'));p.check_returncode()
'''
(work/'stage.py').write_text(stage)
launch='''from pathlib import Path
import subprocess,json
c=json.loads(Path('work/w176-build03/stage-config.json').read_text())
code='import pathlib,subprocess,json,hashlib\\nr=pathlib.Path('+repr(c['remote_root'])+')\\n'
code+='assert json.loads((r/\"stage-ready.json\").read_text())[\"source\"]=='+repr(c['source'])+'\\n'
code+='assert hashlib.sha256((r/\"build.py\").read_bytes()).hexdigest()=='+repr(c['payloads']['build.py'])+'\\n'
code+=\"assert not (r/'build-state.json').exists(),'build already attempted'\\nfor n in ['efsd','efs-fuse']:assert subprocess.run(['pgrep','-x',n],capture_output=True).returncode==1\\n\"
unit=c['build_unit']
code+='q=subprocess.run([\"systemctl\",\"--user\",\"show\",'+repr(unit)+',\"-p\",\"LoadState\",\"--value\"],capture_output=True,text=True);assert q.stdout.strip()==\"not-found\",q.stdout\\n'
code+='subprocess.run([\"systemd-run\",\"--user\",\"--unit=\"+'+repr(unit)+',\"-p\",\"MemoryMax=2G\",\"-p\",\"RuntimeMaxSec=2100\",\"-p\",\"TimeoutStopSec=30\",\"-p\",\"Restart=no\",\"-p\",\"KillMode=control-group\",\"/usr/bin/python3\",str(r/\"build.py\")],check=True,timeout=15)\\n'
p=subprocess.run(['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ConnectionAttempts=1','windows'],input=("python3 - <<'L'\\n"+code+"L\\nexit\\n").encode(),capture_output=True,timeout=30)
print(p.stdout.decode(errors='replace'),p.stderr.decode(errors='replace'));p.check_returncode()
'''
(work/'launch.py').write_text(launch);(out/'build.py').write_bytes((work/'build.py').read_bytes())
plan={'status':'LOCAL_ONLY_AWAITING_INDEPENDENT_REVIEW_NOT_STAGED_OR_BUILT','kind':'FRESH_PERMISSION_CORRECT_CANDIDATE_NORMAL_BUILD_ONLY','source':pin,'tree':tree,'identity':identity,'remote_root':r,'build_root':b,'build_unit':unit,'archive':verification,'configuration':config,'commands':{'stage':'python3 work/w176-build03/stage.py','launch':'python3 work/w176-build03/launch.py','normal_make':['/usr/bin/make','-j2','efsd','efs-fuse','efs-mgmt','CC=/usr/bin/gcc','EFS_GIT_ID='+pin,'EFS_GIT_DESCRIBE='+pin,'EFS_GIT_BRANCH=final-candidate-3fdce1dd','EFS_BUILD_TIME=<one actual UTC build-start value>']},'bounds':{'stage_remote_seconds':120,'stage_ssh_connection_seconds':10,'stage_ssh_total_seconds':180,'launch_systemd_client_seconds':15,'launch_ssh_total_seconds':30,'build_make_seconds':1800,'unit_runtime_seconds':2100,'unit_timeout_stop_seconds':30,'unit_memory_max':'2G','make_jobs':2,'toolchain_and_dependency_probe_seconds_each':10},'freshness':'exclusive roots mustnotexist; no previousobject/binary reuse; archivecommitheader/all4948Gitblobs verified locally, rawtarSHA+compressedSHA+4948sourceSHA verifiedremote beforebuild andagainafterbuild','normal_environment':'stock/usr/bin/gcc; no extra flags, EFS/LD/compiler/Make overrides rejected; existingFUSE3/libibverbs deps only, no installs/privateSANwrappers','actual_receipts':['source-manifest.json','stage-ready.json','build-state.json','build-command.json','build.log','toolchain/dependency probes.stdout/.stderr/.json','gcc-native-target.stdout','Makefile.txt','make.exit','binary-sha256.txt','binary-versions.json','binary ldd outputs','source-integrity-after-build.json','build-result.json','build.exit','build-failure.json iffailure','systemd unit/cgroupresult oncollection'],'source_flags':'exact frozen candidate Makefile normal defaults; all actual compile/link invocations retained in build.log; no O0/extra instrument/sanitizerdefines','no_workload':True,'no_measurement':True,'no_candidate_gate_claim':True,'failure_policy':'preservefailedstage/buildroots/logs. IfSSH/launchclienttimesoutafterpossibleunitcreation, inspectthisexactownedunitbeforeanyretry. Buildunitcgroupcontrols onlyitsowncompilerdescendants, noEFSservices/workloadsstarted. Noautomaticidentityrestart, dependencyinstall, OOMlimitincrease oroldbinaryfallback.','old_evidence':'allpriorFAILs/stores/builds unchanged; historical4ca code NOTused as currentbaseline','local_files':{str(work/n):sha(work/n) for n in ['prepare.py','prepare-stage.py','stage.py','launch.py','build.py','stage-config.json','source-manifest.json','source.tar.gz']}}
(out/'stage-build-plan.json').write_text(json.dumps(plan,indent=2)+'\n');print('plan_sha256',sha(out/'stage-build-plan.json'));print(json.dumps({k:v for k,v in plan['local_files'].items() if k.endswith('.py')},indent=2))
