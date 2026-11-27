#!/usr/bin/env python3
"""Bounded native/sanitizer recorder controls, with exact reproducible identities."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import shlex
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[4]
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('p3j_reduce',HERE/'reduce.py')
reducer=importlib.util.module_from_spec(spec);spec.loader.exec_module(reducer)
identity_spec=importlib.util.spec_from_file_location('p3j_identity',HERE/'instrument.py')
identity_module=importlib.util.module_from_spec(identity_spec);identity_spec.loader.exec_module(identity_module)
def sha(data):return hashlib.sha256(data).hexdigest()
def source_identity(root=ROOT):
    if (root/'p3j-archive.json').exists():return identity_module.source_identity(root)
    try:
        top=Path(subprocess.check_output(['git','rev-parse','--show-toplevel'],cwd=root,text=True,stderr=subprocess.DEVNULL).strip())
        if top.resolve()!=root.resolve():raise ValueError('enclosing repository is not this source tree')
        return dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),
                    source_dirty=bool(subprocess.check_output(['git','status','--porcelain'],cwd=root)),source_identity='git')
    except (subprocess.CalledProcessError,ValueError):
        commit=os.environ.get('EFS_SOURCE_COMMIT')
        if commit is not None and not re.fullmatch(r'[0-9a-f]{40}',commit):
            raise ValueError('invalid EFS_SOURCE_COMMIT')
        return dict(source_commit=commit,source_dirty=None,source_identity='archive; exact per-file hashes recorded',
                    source_build_id=os.environ.get('EFS_GIT_ID'))

def produce(out=None):
    if out:out.mkdir(parents=True,exist_ok=False)
    result={**source_identity(),
            'platform':platform.platform(),'meaning':'native recorder control; live host NOTRUN',
            'sources':{str(p.relative_to(ROOT)):sha(p.read_bytes()) for p in [*HERE.iterdir(),* (ROOT/'include/efs').glob('*.h'),* (ROOT/'src/server').glob('group_view*.h'),ROOT/'scripts/evidence/p3j/p3j_windows.py',ROOT/'src/server/apply_wait.h',ROOT/'src/raft/raft.c',ROOT/'src/raft/raft_mem.c',ROOT/'src/common/batch_obs.c',ROOT/'tests/test_raft.c',ROOT/'scripts/evidence/stage3/telemetry_stub.c'] if p.is_file()},'cases':{}}
    try:
        with tempfile.TemporaryDirectory(prefix='efs-p3j-') as td:
            binary=Path(td)/'control'
            argv=shlex.split(os.environ.get('CC','cc'))+['-std=c99','-D_POSIX_C_SOURCE=200809L','-Wall','-Wextra','-Werror','-pthread']+shlex.split(os.environ.get('EFS_TEST_CFLAGS',''))+[str(HERE/'control.c'),'-o',str(binary)]
            result['argv']=argv
            result['compiler']=subprocess.check_output(shlex.split(os.environ.get('CC','cc'))+['--version'],text=True,timeout=15)
            build=subprocess.run(argv,capture_output=True,text=True,timeout=60)
            result['build_stdout']=build.stdout;result['build_stderr']=build.stderr
            if build.returncode:raise RuntimeError(build.stderr)
            adapter=argv[:argv.index(str(HERE/'control.c'))]+['-Wno-unused-function','-I'+str(ROOT/'include'),'-I'+str(ROOT/'src/server'),'-c',str(HERE/'adapter_compile.c'),'-o',str(Path(td)/'adapter.o')]
            result['adapter_argv']=adapter
            check=subprocess.run(adapter,capture_output=True,text=True,timeout=60)
            result['adapter_stderr']=check.stderr
            if check.returncode:raise RuntimeError(check.stderr)
            result['adapter_sha256']=sha((Path(td)/'adapter.o').read_bytes())
            result['binary_sha256']=sha(binary.read_bytes())
            spec2=importlib.util.spec_from_file_location('p3j_instrument',HERE/'instrument.py')
            patcher=importlib.util.module_from_spec(spec2);spec2.loader.exec_module(patcher)
            core_source=Path(td)/'raft.c';core_source.write_text(patcher.instrument_core((ROOT/'src/raft/raft.c').read_text()))
            fixture=Path(td)/'core_control.c'
            prefix=(ROOT/'tests/test_raft.c').read_text().split('static void test_election_i1(void)',1)
            if len(prefix)!=2:raise ValueError('real-core fixture boundary changed')
            fixture.write_text(prefix[0]+(HERE/'core_control.c').read_text())
            core_binary=Path(td)/'core-control'
            core_argv=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-D_GNU_SOURCE','-pthread','-Wall','-Wextra','-Werror','-Wno-unused-function','-I'+str(ROOT/'include'),'-I'+str(HERE)]+shlex.split(os.environ.get('EFS_TEST_CFLAGS',''))+[str(fixture),str(core_source),str(ROOT/'src/raft/raft_mem.c'),str(ROOT/'src/common/batch_obs.c'),str(ROOT/'scripts/evidence/stage3/telemetry_stub.c'),'-o',str(core_binary)]
            result['core_argv']=core_argv
            build_core=subprocess.run(core_argv,capture_output=True,text=True,timeout=60)
            result['core_build_stderr']=build_core.stderr
            if build_core.returncode:raise RuntimeError(build_core.stderr)
            run_core=subprocess.run([str(core_binary)],capture_output=True,timeout=15,check=True)
            if out:
                (out/'core.jsonl').write_bytes(run_core.stdout)
                (out/'core.stderr').write_bytes(run_core.stderr)
            result['core_binary_sha256']=sha(core_binary.read_bytes())
            result['core_generated_sha256']=sha(core_source.read_bytes())
            result['core_fixture_sha256']=sha(fixture.read_bytes())
            result['core_raw_sha256']=sha(run_core.stdout)
            result['core_summary']=reducer.reduce(run_core.stdout)
            for mode in range(11):
                run=subprocess.run([str(binary),str(mode)],capture_output=True,timeout=15,check=True)
                if out:
                    (out/f'{mode}.jsonl').write_bytes(run.stdout)
                    (out/f'{mode}.stderr').write_bytes(run.stderr)
                case={'raw_sha256':sha(run.stdout),'raw':run.stdout.decode()}
                if mode<8 or mode==10:case['summary']=reducer.reduce(run.stdout)
                else:
                    try:reducer.reduce(run.stdout)
                    except ValueError as e:case['expected_refusal']=str(e)
                    else:raise AssertionError('overflow was accepted')
                result['cases'][str(mode)]=case
        if any(sha((ROOT/p).read_bytes())!=h for p,h in result['sources'].items()):raise ValueError('sources changed during capture')
    except Exception as e:
        if out:(out/'failure.txt').write_text(str(e)+'\n')
        raise
    finally:
        if out:
            compact=dict(result,cases={k:{x:y for x,y in v.items() if x!='raw'} for k,v in result['cases'].items()})
            (out/'result.json').write_text(json.dumps(compact,indent=2)+'\n')
    return result
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--out',type=Path,required=True);a=ap.parse_args()
    r=produce(a.out);print(json.dumps({k:v.get('summary',v.get('expected_refusal')) for k,v in r['cases'].items()},indent=2))
