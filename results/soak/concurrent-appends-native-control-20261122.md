# Concurrent append timeout: native controls

Verdict: native controls PASS; EFS timeout cause OPEN. This is diagnostic
comparison evidence for `concurrent_appends`, not a product fix or an EFS
latency/integrity qualification.

The active `mac-continuous-devel-24h-20261121-01` run recorded one timeout
at the original 120-second budget in coverage round 6. A timeout does not
establish lost, duplicated or torn records: the final content assertions may
not have executed. The active deployment remains unchanged.

## Identity and method

Exact suite source: `5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`,
`tests/posix/posix_suite.py`, SHA-256
`1dad29933d47cbf06678f640a1075fb5c6f1ba557c722b2001dab522c604a9cd`.
No EFS binary participates in these controls. The original function creates
four threads, each opening, appending and closing 50 records. Its unchanged
assertions check all 200 records exactly once, without torn or extra records.
Each invocation gets a fresh native temporary directory; three invocations
run in one child with a 15-second outer deadline. This is a shorter native
control deadline, not a replacement for the EFS case's 120-second budget.

- macOS 26.6.2 ARM64, Python 3.15.2: PASS in 0.157226, 0.384355,
  and 0.507194 seconds.
- Existing Tart VM `efs3`, Fedora Linux 6.14.0-63.fc42 aarch64,
  glibc 2.41, Python 3.13.13: PASS in 0.004350, 0.003215,
  and 0.004118 seconds. Native child address space capped at 256 MiB;
  `MALLOC_ARENA_MAX=2` applies only to this Python control.

Buffered Python file opens with the original `_write_full` syscall loop;
no FUSE mount, network transport, cluster or background EFS load is exercised
by the temporary fixture. Temporary copied source and generated payloads
were removed. No services, memory/disk guards or active run settings changed.
Compact receipts are in the local run directory
`/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01/`:
`concurrent-appends-native-control.json` and
`concurrent-appends-linux-native-control.json`.

## Reproduction

Prerequisites: Python 3, Git checkout containing the exact commit above,
and a native temporary filesystem. Run this from that checkout on either
host. The Linux cap and allocator setting reproduce the Linux control;
macOS keeps the inherited environment and address space limits.

```sh
python3 - <<'PY'
import os, pathlib, platform, subprocess, sys, tempfile
rev = '5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15'
source = subprocess.check_output(['git', 'show', rev + ':tests/posix/posix_suite.py'])
driver = '''import runpy,tempfile,time,json,sys
m=runpy.run_path(sys.argv[1]); rows=[]
for i in range(3):
 with tempfile.TemporaryDirectory(prefix='efs-append-control-') as d:
  start=time.monotonic(); m['concurrent_appends'](d)
  rows.append({'iteration':i,'seconds':time.monotonic()-start,'verdict':'PASS'})
print(json.dumps(rows))
'''
kwargs = {}
if platform.system() == 'Linux':
 import resource
 def limit():
  resource.setrlimit(resource.RLIMIT_AS, (256*1024*1024, 256*1024*1024))
 kwargs = {'env': dict(os.environ, MALLOC_ARENA_MAX='2'), 'preexec_fn': limit}
with tempfile.TemporaryDirectory(prefix='efs-append-native-') as d:
 p=pathlib.Path(d)/'posix_suite.py'; p.write_bytes(source)
 subprocess.run([sys.executable,'-c',driver,str(p)],check=True,timeout=15,**kwargs)
PY
```

A passing run deletes all fixtures automatically. On an outer timeout, the
child is killed and reaped by `subprocess.run`; inspect and remove only its
owned `efs-append-control-*` temporary directory, which may remain because
the child's context manager could not run. Do not point this native control
at an active EFS mount.

## Remaining gate

Controlled isolated EFS reproduction and per-phase attribution are NOTRUN.
Native success rules out neither load-dependent EFS contention nor storage
latency. Do not infer a product defect location, data corruption, or a fix
from this comparison; preserve the original timeout result and deadline.
