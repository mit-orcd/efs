"""Fresh stock-compiler candidate build only; never starts a cluster or workload."""
from pathlib import Path
import os,sys,json,time,hashlib,subprocess,datetime,traceback
ROOT=Path('/home/mike/efs-artifacts/windows-final-build-20261130-3fdce1dd-03')
BUILD=Path('/tmp/efs-windows-final-build-20261130-3fdce1dd-03-build')
PIN='3fdce1ddb9d44f0496484e509d740a6465beddcd';TREE='846582446d311ead86d51066127ab95833c5f4a7'
phase='preflight';started=time.time();completed=False

def write(n,v):
 p=ROOT/n;p.write_text(json.dumps(v,indent=2)+'\n')
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for c in iter(lambda:f.read(1024*1024),b''):h.update(c)
 return h.hexdigest()
def command(name,args,timeout=10,cwd=None):
 t=time.time();p=subprocess.run([str(x) for x in args],capture_output=True,text=True,timeout=timeout,cwd=cwd)
 (ROOT/(name+'.stdout')).write_text(p.stdout);(ROOT/(name+'.stderr')).write_text(p.stderr)
 write(name+'.json',{'argv':[str(x) for x in args],'time':t,'elapsed':time.time()-t,'returncode':p.returncode})
 assert p.returncode==0,(name,p.returncode)
 return p.stdout
try:
 forbidden={'CC','CFLAGS','CXXFLAGS','CPPFLAGS','LDFLAGS','EXTRA_DEFS','MAKEFLAGS','MFLAGS','LD_PRELOAD','LD_LIBRARY_PATH','LIBRARY_PATH','CPATH','C_INCLUDE_PATH','GCC_EXEC_PREFIX','COMPILER_PATH','PKG_CONFIG_PATH'}
 bad=[k for k,v in os.environ.items() if v and (k in forbidden or k.startswith('EFS_'))];assert not bad,{'unexpected_override_names':bad}
 for n in ['efsd','efs-fuse']:assert subprocess.run(['pgrep','-x',n],capture_output=True).returncode==1,'host occupied: '+n
 assert ROOT.name=='windows-final-build-20261130-3fdce1dd-03' and BUILD.name=='efs-windows-final-build-20261130-3fdce1dd-03-build'
 assert not any((BUILD/n).exists() for n in ['efsd','efs-fuse','efs-mgmt']),'binaries already exist'
 import shutil
 assert shutil.disk_usage(ROOT).free>5*1024**3 and shutil.disk_usage('/').free>1024**3
 mem=int(next(x.split()[1] for x in Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')));assert mem>200*1024
 m=json.loads((ROOT/'source-manifest.json').read_text());bad=[n for n,v in m['regular_files'].items() if not (BUILD/n).is_file() or digest(BUILD/n)!=v['sha256']];assert not bad,bad
 for n,target in m['symlinks'].items():assert (BUILD/n).is_symlink() and os.readlink(BUILD/n)==target,n
 write('build-state.json',{'phase':phase,'source':PIN,'tree':TREE,'started':started,'source_files_verified':len(m['regular_files']),'memory_available_kib':mem,'free_bytes':shutil.disk_usage(ROOT).free})
 command('uname',['uname','-a']);command('gcc-version',['/usr/bin/gcc','--version']);command('gcc-target',['/usr/bin/gcc','-dumpmachine']);command('gcc-native-target',['/usr/bin/gcc','-Q','--help=target','-march=native','-mtune=native']);command('make-version',['/usr/bin/make','--version']);command('python-version',['python3','--version']);command('dependency-versions',['pkg-config','--modversion','fuse3','libibverbs']);command('dependency-flags',['pkg-config','--cflags','--libs','fuse3','libibverbs'])
 (ROOT/'os-release.txt').write_text(Path('/etc/os-release').read_text());(ROOT/'Makefile.txt').write_bytes((BUILD/'Makefile').read_bytes())
 build_time=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
 argv=['/usr/bin/make','-j2','efsd','efs-fuse','efs-mgmt','CC=/usr/bin/gcc','EFS_GIT_ID='+PIN,'EFS_GIT_DESCRIBE='+PIN,'EFS_GIT_BRANCH=final-candidate-3fdce1dd','EFS_BUILD_TIME='+build_time]
 write('build-command.json',{'argv':argv,'cwd':str(BUILD),'source':PIN,'tree':TREE,'build_time':build_time,'compiler':'stock /usr/bin/gcc','flags':'normal frozen Makefile defaults, no extra defines/sanitizer wrappers; exact compile/link commands in build.log','command_timeout_seconds':1800,'unit_memory_max':'2G','unit_runtime_max_seconds':2100})
 phase='make';write('build-state.json',{'phase':phase,'source':PIN,'tree':TREE,'started':started})
 with (ROOT/'build.log').open('w') as log:p=subprocess.run(argv,cwd=BUILD,stdout=log,stderr=subprocess.STDOUT,timeout=1800)
 (ROOT/'make.exit').write_text(str(p.returncode)+'\n');assert p.returncode==0,'normal build failed'
 phase='identities';versions={};hashes={};dependencies={}
 bad=[n for n,v in m['regular_files'].items() if not (BUILD/n).is_file() or digest(BUILD/n)!=v['sha256']];assert not bad,{'source_changed_during_build':bad}
 write('source-integrity-after-build.json',{'source':PIN,'tree':TREE,'regular_files_verified':len(m['regular_files']),'mismatches':[]})
 for n in ['efsd','efs-fuse','efs-mgmt']:
  versions[n]=command(n+'-version',[BUILD/n,'--version']).strip();assert PIN in versions[n],(n,versions[n]);hashes[n]=digest(BUILD/n)
  dependencies[n]=command(n+'-ldd',['ldd',BUILD/n]);assert not any(x in dependencies[n] for x in ['libasan','libtsan','libubsan']),'sanitized binary'
 (ROOT/'binary-sha256.txt').write_text(''.join(h+'  '+n+'\n' for n,h in hashes.items()));write('binary-versions.json',versions)
 write('build-result.json',{'status':'NORMAL_BUILD_COMPLETE','source':PIN,'tree':TREE,'source_archive_sha256':'e3a999b451c634c40c010634bbf86867a438c8bbcce4210a1ab34dee37e43b3d','raw_tar_sha256':'c4361633a1b846ddbf81ca6c9c272e68307c4602e48a77da3355ea3d17cf1d3c','build_root':str(BUILD),'started':started,'finished':time.time(),'elapsed':time.time()-started,'actual_make_argv':argv,'versions':versions,'binaries':hashes,'normal_binary_dependencies':dependencies,'source_files_verified_before_build':len(m['regular_files']),'workload_started':False,'gates_claim':'normal candidate build only; no test/measurement gate claim'})
 completed=True;(ROOT/'build.exit').write_text('0\n')
except BaseException as e:
 write('build-failure.json',{'phase':phase,'source':PIN,'tree':TREE,'time':time.time(),'error':traceback.format_exc()});(ROOT/'build.exit').write_text('1\n');raise
finally:
 write('build-state.json',{'phase':'COMPLETE' if completed else 'FAILED','source':PIN,'tree':TREE,'started':started,'finished':time.time(),'completed':completed,'workload_started':False})
