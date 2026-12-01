#!/usr/bin/env python3
"""Qualification for D39 dispatch, bounded restart grace and K121 log batching.

Run in a fresh Linux checkout with native binaries/dependencies available:
  python3 scripts/evidence/test-efficiency/run_gates.py --output /path/evidence \
    --scratch /tmp/efs-test-eff-unique --jobs 8 --phase full
Phases: build, focused, full, live. Source tracked bytes are checked before/after.
Output and scratch must be outside the source checkout. No shared processes
are signalled; a command timeout kills only its newly-created process group.
"""
import argparse, hashlib, json, os, platform, shutil, signal, subprocess, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

def tracked():
    return {os.fsdecode(raw): hashlib.sha256(
        os.fsencode(os.readlink(ROOT/os.fsdecode(raw))) if (ROOT/os.fsdecode(raw)).is_symlink()
        else (ROOT/os.fsdecode(raw)).read_bytes()).hexdigest()
        for raw in subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).split(b'\0') if raw}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--scratch',type=Path,required=True)
    p.add_argument('--jobs',type=int,choices=(4,8),default=8)
    p.add_argument('--phase',choices=('build','focused','full','live'),required=True)
    a=p.parse_args();out=a.output.resolve();scratch=a.scratch.resolve()
    assert not out.is_relative_to(ROOT) and not scratch.is_relative_to(ROOT)
    out.mkdir(parents=True,exist_ok=False);scratch.mkdir(parents=True,exist_ok=True)
    sha=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    branch=subprocess.check_output(['git','rev-parse','--abbrev-ref','HEAD'],cwd=ROOT,text=True).strip()
    before=tracked();assert not subprocess.check_output(['git','diff','HEAD','--name-only'],cwd=ROOT,text=True)
    env=dict(os.environ,TMPDIR=str(scratch),EFS_TEST_JOBS=str(a.jobs),EFS_BUILD_JOBS='16',
             EFS_GIT_ID=sha,EFS_GIT_DESCRIBE=sha,EFS_GIT_BRANCH=branch)
    for key in ('EFS_TEST_TARGET','EFS_TEST_CMD_TIMEOUT','EFS_TEST_TSAN','EFS_TEST_SANITIZE','EFS_SANITIZE','EFS_LEAK_WRAP','EFS_TEST_CURSOR_CHECKPOINT','PYTHONPATH','LD_PRELOAD','MAKEFLAGS'):
        assert not env.get(key),('unexpected override',key)
    manifest=dict(source=sha,branch=branch,tree=subprocess.check_output(['git','rev-parse','HEAD^{tree}'],cwd=ROOT,text=True).strip(),
        files=before,host=platform.node(),python=platform.python_version(),platform=platform.platform(),
        jobs=a.jobs,phase=a.phase,uptime=subprocess.check_output(['uptime'],text=True),
        environment={k:v for k,v in env.items() if k in ('TMPDIR','EFS_TEST_JOBS','EFS_FUSE_PREFIX','EFS_CLUSTER_SCRIPTS','CPATH','PKG_CONFIG_PATH','LD_LIBRARY_PATH')})
    (out/'identity.json').write_text(json.dumps(manifest,indent=2)+'\n')
    tests=['tests/test_d39_shard_coverage.py','tests/test_gc_start_readiness.py','tests/test_gc_preferred_placement.py','tests/test_k121_log_counts.py','tests/test_applied_checkpoint_processes.py','tests/test_d39_parallel.py','tests/test_applied_checkpoint_oracle.py']
    commands=[]
    if a.phase=='build':commands=[['make','-j16','all'],['make','-j16','efsd'],['make','-j16','test-bins']]
    if a.phase=='focused':
        commands=[['python3','-m','py_compile',*tests,'tests/test_d39_model.py','tests/test_k121_late_entry.py','tests/live/gc_reclamation.py','tests/live/applied_checkpoint_replay.py']]
        commands += [['python3',t] for t in tests]
        commands += [['python3','tests/test_d39_model.py','--shard',str(i)+'/3','--workers','3'] for i in range(3)]
        commands += [['python3','tests/test_d39_model.py']]
    if a.phase=='full':commands=[['bash','scripts/make_test_summary.sh'],['python3','tests/test_make_test_recipe.py'],['python3','scripts/gen_settings.py','--check'],['make','docs-check']]
    if a.phase=='live':
        for name in ('a','b'):(scratch/name).mkdir(exist_ok=True)
        modes=[[],['--wal-tail-recovery'],['--kv-wal-persistence-only'],['--applied-checkpoint-replay-only'],
               ['--expiry','--expiry-only','--disable-efs-commands'],['--session-append'],['--deferred-close'],['--applied-checkpoint-replay-only']]
        for i,mode in enumerate(modes):
            cmd=['python3','tests/live/gc_reclamation.py','--root',str(scratch/'a'),'--root',str(scratch/'b'),'--port',str(22500+i*20)]+mode
            commands.append(cmd)
    manifest['binaries_before']={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in ('efsd','efs-fuse','efs-mgmt','tests/faults/efsd') if (ROOT/name).is_file()}
    (out/'identity.json').write_text(json.dumps(manifest,indent=2)+'\n')
    rows=[]
    for i,cmd in enumerate(commands):
        assert tracked()==before,'tracked source changed during qualification'
        started=time.monotonic();rc=None;limit=9000 if cmd==['bash','scripts/make_test_summary.sh'] else 3600
        command_env=dict(env)
        if a.phase=='live' and i==7:command_env['EFS_TEST_CURSOR_CHECKPOINT']='1'
        with (out/('%02d.log'%i)).open('wb') as log:
            proc=subprocess.Popen(cmd,cwd=ROOT,env=command_env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
            try:rc=proc.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL);proc.wait();rc=124
        row=dict(index=i,command=cmd,rc=rc,seconds=time.monotonic()-started,log='%02d.log'%i,cursor_mode_requested=command_env.get('EFS_TEST_CURSOR_CHECKPOINT')=='1')
        rows.append(row);(out/'commands.json').write_text(json.dumps(rows,indent=2)+'\n');print(json.dumps(row),flush=True)
        if cmd==['bash','scripts/make_test_summary.sh']:
            for name in ('summary.txt','timings.tsv','cmds.txt','cmds.raw','build.log','enum.log','progress.txt'):
                if (ROOT/name).exists():shutil.copy2(ROOT/name,out/name)
            for f in (ROOT/'tmp').glob('fail-*.log'):shutil.copy2(f,out/f.name)
        if a.phase=='build' and rc:break
    assert tracked()==before,'tracked source changed after qualification'
    binaries={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in ('efsd','efs-fuse','efs-mgmt','tests/faults/efsd') if (ROOT/name).is_file()}
    result=dict(source=sha,phase=a.phase,rows=rows,tracked_unchanged=True,binaries=binaries,rc=int(any(r['rc'] for r in rows)))
    (out/'complete.json').write_text(json.dumps(result,indent=2)+'\n')
    (out/'SHA256SUMS').write_text(''.join(hashlib.sha256(f.read_bytes()).hexdigest()+'  '+f.name+'\n' for f in sorted(out.iterdir()) if f.is_file() and f.name!='SHA256SUMS'))
    return result['rc']
if __name__=='__main__':raise SystemExit(main())
