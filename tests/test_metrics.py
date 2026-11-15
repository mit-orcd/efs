#!/usr/bin/env python3
"""Build real bounded collector; exercise modes, concurrent collection and exit."""
import copy, importlib.util, json, os, pathlib, subprocess, tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
main_source=(ROOT/'src/client/efs_fuse/main.c').read_text()
assert main_source.index('efs_metrics_start()') > main_source.index('pid_t child = fork()')
assert main_source.index('efs_metrics_start()') < main_source.index('int session_rc = efs_client_session_start()')
with tempfile.TemporaryDirectory(prefix='efs-metrics-') as td:
    binary=pathlib.Path(td)/'metrics'
    subprocess.run([os.environ.get('CC','cc'),'-std=c99','-D_GNU_SOURCE','-D_FORTIFY_SOURCE=2','-Wall','-Wextra','-Werror','-O2','-pthread','-Iinclude','tests/test_metrics.c','-o',str(binary)],cwd=ROOT,check=True)
    subprocess.run([str(binary),'sink-errors'],check=True)
    for mode in ('off','counters','sampled','full'):
        env=dict(os.environ,EFS_METRICS=mode)
        env.pop('EFS_METRICS_PATH',None)
        result=subprocess.run([str(binary),mode],env=env,capture_output=True,text=True,check=True)
        report=json.loads(result.stdout)
        assert len(report['stages'])==16
        if mode=='sampled': assert report['sample_every']==64
    env=dict(os.environ,EFS_METRICS='counters')
    env.pop('EFS_METRICS_PATH',None)
    subprocess.run([str(binary),'capacity'],env=env,check=True)
    spec=importlib.util.spec_from_file_location('report',ROOT/'scripts/metrics_report.py')
    report_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(report_module)
    later=copy.deepcopy(report);later['monotonic_us']+=1000000
    assert all(r['calls']==0 for r in report_module.rows(later,report))
    for key in ('pid','mode','process_start_us'):
        bad=copy.deepcopy(later);bad[key]+=1
        try: report_module.rows(bad,report)
        except ValueError: pass
        else: raise AssertionError('mismatched identity accepted')
    bad=copy.deepcopy(later);bad['stages'][0]['samples']+=1
    try: report_module.rows(bad)
    except ValueError: pass
    else: raise AssertionError('torn publication accepted')
    io=pathlib.Path(td)/'io'
    subprocess.run([os.environ.get('CC','cc'),'-std=c99','-D_GNU_SOURCE','-O2','-pthread','-Iinclude','-Isrc/common','-Ideps/blake3','tests/test_iostats_snapshot.c','src/server/iostats.c','-o',str(io)],cwd=ROOT,check=True)
    for iomode in ('off','counters','full'):
        subprocess.run([str(io),iomode],env=dict(os.environ,EFS_IO_STATS=iomode),check=True)
    env=dict(os.environ,EFS_METRICS='invalid')
    subprocess.run([str(binary),'invalid'],env=env,check=True,capture_output=True)
    output=pathlib.Path(td)/'snapshot.json'
    env=dict(os.environ,EFS_METRICS='full',EFS_METRICS_PATH=str(output))
    subprocess.run([str(binary),'full'],env=env,check=True,capture_output=True)
    json.loads(output.read_text())
    assert output.stat().st_size<16384 and output.stat().st_mode&0o777==0o600
    before=output.read_bytes()
    subprocess.run([str(binary),'invalid'],env=env,check=True,capture_output=True)
    assert output.read_bytes()==before
print('metrics: modes, concurrent snapshots, retirement/reuse, errno, bounded file and overwrite refusal PASS')
