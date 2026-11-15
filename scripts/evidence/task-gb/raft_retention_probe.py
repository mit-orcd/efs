#!/usr/bin/env python3
"""Build/run production disk-store probe. OUT must be new and outside Git.
Bound: 180s execution, ~2.5 GiB scratch. No daemons, mounts, ports or faults.
Keeps raw log, exact command/environment/source hashes and binary on failure.
Successful stores removed only after child exit; logs/binary retained.
Usage: python3 scripts/evidence/task-gb/raft_retention_probe.py OUT [--sync]
"""
import argparse, hashlib, json, os, platform, shlex, shutil, subprocess, time
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('out', type=Path)
p.add_argument('--sync', action='store_true')
p.add_argument('--early-snapshot', action='store_true', help='force snapshot/rotate at 211 MiB as a counterexample')
a = p.parse_args()
root = Path(__file__).resolve().parents[3]
out = a.out.resolve()
assert not out.is_relative_to(root), 'raw evidence must be outside Git'
out.mkdir(parents=True, exist_ok=False)
for name in ('raft_retention_probe.c', 'raft_retention_probe.py'):
    shutil.copyfile(Path(__file__).with_name(name), out/name)
src = ['scripts/evidence/task-gb/raft_retention_probe.c', 'src/raft/raft_disk.c',
       'src/raft/raft_log.c', 'src/common/checksum.c', 'src/common/batch_obs.c',
       'src/common/telemetry.c', 'src/common/log_ts.c',
       'src/common/metrics.c']   # raft_log.c's EFS_METRIC_SCOPE (devel-metrics)
# The unused telemetry reporter's timestamp wrapper uses Linux fopencookie.
# Dead-strip it on Darwin; disk logging still uses the real telemetry module.
if platform.system() == 'Darwin': src.remove('src/common/log_ts.c')
cc = shlex.split(os.environ.get('CC', 'cc'))
gc = '-Wl,--gc-sections' if platform.system() == 'Linux' else '-Wl,-dead_strip'
cmd = cc + ['-std=gnu11', '-D_GNU_SOURCE', '-DEFS_FAULTS=0', '-O2', '-Wall',
            '-Wextra', '-Werror', '-ffunction-sections', '-fdata-sections']
cmd += ['-I'+str(root/x) for x in ['include', 'src/raft', 'src/common', 'deps/blake3']]
cmd += [str(root/x) for x in src] + ['-pthread', '-lm', gc, '-o', str(out/'probe')]
env = {k:v for k,v in os.environ.items() if not k.startswith('EFS_FAULT_') and k not in ('PROBE_SYNC','PROBE_EARLY')}
if a.sync: env['PROBE_SYNC'] = '1'
if a.early_snapshot: env['PROBE_EARLY'] = '1'
identity = dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),
                diff=subprocess.check_output(['git','diff','--binary'],cwd=root,text=True),
                system=platform.uname()._asdict(), compiler=subprocess.check_output(cc+['--version'],text=True),
                build_command=cmd, run_command=[str(out/'probe'),str(out/'store')],
                sync=a.sync, early_snapshot=a.early_snapshot, faults=0, started_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
                source_sha256={str(x.relative_to(root)):hashlib.sha256(x.read_bytes()).hexdigest()
                               for x in sorted(root.rglob('*')) if x.is_file() and
                               (str(x.relative_to(root)) in src or x.suffix=='.h')})
(out/'identity.json').write_text(json.dumps(identity,indent=2)+'\n')
try:
    with (out/'build.log').open('w') as log:
        subprocess.run(cmd,cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=120)
    with (out/'run.log').open('w') as log:
        subprocess.run(identity['run_command'],cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=180)
    shutil.rmtree(out/'store')  # child exited; driver creates no other processes/mounts
    (out/'PRUNED.txt').write_text('Removed synthetic store after successful child exit; rebuild with recorded commands. No original store used.\n')
finally:
    (out/'SHA256SUMS').write_text(''.join(hashlib.sha256(x.read_bytes()).hexdigest()+'  '+x.name+'\n' for x in sorted(out.iterdir()) if x.is_file() and x.name!='SHA256SUMS'))
print((out/'run.log').read_text())
