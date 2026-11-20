#!/usr/bin/env python3
"""Stage exact repair binaries and bounded harness; starts no service."""
import hashlib,json,subprocess,time,sys
from pathlib import Path
L=Path(sys.argv[1]).resolve()
S=Path(__file__).resolve().parents[2]
IDENTITY=sys.argv[2]
assert IDENTITY.startswith('mac-validation-') and all(c.isalnum() or c=='-' for c in IDENTITY)
R='/data1/efs/evidence/'+IDENTITY
B=sys.argv[3]
assert B.startswith('/data1/efs/evidence/') and all(c.isalnum() or c in '/-_' for c in B)
HOSTS=['efs1','efs2','efs3']
BUILD=json.loads((L/'build.json').read_text());EXPECTED=BUILD['hashes']
PROBE=BUILD.get('probe')
assert PROBE in (None,'symlink-postcreate','symlink-atomic','symlink-replay','symlink-crossgroup','deep-phase')
PORT=BUILD.get('port',19433)
assert PORT in (19433,19434) and (PORT==19433 or PROBE=='deep-phase')
assert set(EXPECTED)=={'efsd','efs-fuse','efs-mgmt'}
assert len(BUILD['source'])==40 and all(c in '0123456789abcdef' for c in BUILD['source'])
def ssh(h,c,data=None):
 return subprocess.run(['ssh','-o','ConnectTimeout=8',h,c],input=data,capture_output=True,check=True,timeout=60).stdout
assert not (L/'prepared.json').exists(),'already prepared; inspect instead of duplicating'
for h in HOSTS:
 ssh(h,f'test ! -e {R}')
for h in HOSTS:
 ssh(h,f'sudo -n install -d -o efs -g efs {R} {R}/bin {R}/store {R}/mount-a {R}/mount-b')
 for name in ['workload.py','retry_tracker.py','lease_writer.py','store_usage.py']:
  ssh(h,f'sudo -n -u efs tee {R}/{name} >/dev/null',(S/'scripts/soak'/name).read_bytes())
 ssh(h,f'sudo -n -u efs tee {R}/service.py >/dev/null',(S/'scripts/soak/service.py').read_bytes())
for name,digest in EXPECTED.items():
 data=ssh('efs1',f'sudo -n -u efs cat {B}/{name}')
 assert hashlib.sha256(data).hexdigest()==digest
 for h in HOSTS:
  ssh(h,f'sudo -n -u efs tee {R}/bin/{name} >/dev/null',data)
  ssh(h,f'sudo -n chmod 755 {R}/bin/{name}')
  assert ssh(h,f'sha256sum {R}/bin/{name}').decode().split()[0]==digest
manifest={'identity':IDENTITY,'purpose':'bounded distributed repair validation; not continuous run','source':BUILD['source'],'remote_root':R,'prepared_at':time.time(),'binaries':EXPECTED,'hosts':HOSTS,'services_started':False,'original_untouched':True,'probe':PROBE,'port':PORT,'diagnostic':BUILD.get('diagnostic',True),'harness_source':subprocess.check_output(['git','rev-parse','HEAD'],cwd=S,text=True).strip()}
ssh('efs1',f'sudo -n -u efs tee {R}/measure_mtime.py >/dev/null',(S/'scripts/soak/measure_mtime.py').read_bytes())
ssh('efs1',f'sudo -n -u efs tee {R}/coverage.py >/dev/null',(S/'scripts/soak'/('deep_phase_probe.py' if PROBE=='deep-phase' else 'symlink_crossgroup_on_mount.py' if PROBE=='symlink-crossgroup' else 'symlink_replay_on_mount.py' if PROBE=='symlink-replay' else 'symlink_atomic_on_mount.py' if PROBE=='symlink-atomic' else 'symlink_failure_on_mount.py' if PROBE else 'profile_coverage.py')).read_bytes())
if PROBE=='deep-phase':
 ssh('efs1',f'sudo -n -u efs mkdir {R}/observer {R}/posix')
 for src,dest in [('scripts/soak/continuous_coverage.py','continuous_coverage.py'),('scripts/evidence/intel/deepsteps_sitecustomize.py','observer/sitecustomize.py')]:
  ssh('efs1',f'sudo -n -u efs tee {R}/{dest} >/dev/null',(S/src).read_bytes())
 suite=subprocess.check_output(['git','show',BUILD['source']+':tests/posix/posix_suite.py'],cwd=S)
 ssh('efs1',f'sudo -n -u efs tee {R}/posix/posix_suite.py >/dev/null',suite)
(L/'prepared.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(json.dumps(manifest))
