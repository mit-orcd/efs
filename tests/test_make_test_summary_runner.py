#!/usr/bin/env python3
"""Self-test of the runner embedded in scripts/make_test_summary.sh (K25/R1).

Exit 0 must mean "every command ran and passed". A failed or timed-out
command exits 1 with STATUS FAIL; all passing but one NOTRUN/SKIP line exits
3 with STATUS INCOMPLETE. Each failure keeps its full output in
tmp/fail-<index>.log, named on its summary line. The first case is the
reproducer from docs/status/2026-10/devel-integration-review-20261022.md (R1), which
exited 0 before the fix. Runs the extracted Python block in a temporary
directory: no build, no make, no cluster.
"""
from pathlib import Path
import errno, json, ast, contextlib, io, os, shlex, shutil, subprocess, sys, tempfile, time, types

root = Path(__file__).resolve().parents[1]
source = Path(os.environ.get('EFS_SUMMARY_RUNNER_SOURCE', root / 'scripts/make_test_summary.sh')).read_text()
runner = source.split('python3 - <<"EOP"\n', 1)[1].rsplit('\nEOP', 1)[0]


def run(cmds, timeout=None, jobs=None, budget_rows=None, stubs=None, files=()):
    """Run the runner on cmds; return (status, summary lines, directory).
    stubs: {test name: source} written as tests/<name>.py."""
    d = tempfile.mkdtemp(prefix='efs-summary-runner-')
    Path(d, 'cmds.txt').write_text(cmds)
    for f in files: Path(d, f).write_text('built')
    for name, body in (stubs or {}).items():
        Path(d, 'tests').mkdir(exist_ok=True)
        Path(d, 'tests', name + '.py').write_text(body)
    if budget_rows:
        Path(d,'tests').mkdir(exist_ok=True)
        Path(d,'tests/budgets.tsv').write_text(budget_rows)
    env = dict(os.environ, TMPDIR=str(Path(d,"tmp")))
    if timeout is not None:
        env['EFS_TEST_CMD_TIMEOUT'] = str(timeout)
    # Never inherit the outer run's pool size: serial unless a case asks.
    env['EFS_TEST_JOBS'] = str(jobs if jobs is not None else 1)
    r = subprocess.run([sys.executable, '-c', runner], cwd=d, env=env, timeout=60)
    return r.returncode, Path(d, 'summary.txt').read_text().splitlines(), d


def head(line, total, fail, notrun, status):
    want = 'TOTAL %d FAIL %d NOTRUN %d STATUS %s (' % (total, fail, notrun, status)
    assert line.startswith(want), (line, want)


def check_private_fuse_layout(layout, loads=None, fu=False, given=None):
    """Run the real shell entry point with observable make/pkg-config tools.
    The mocked build's efs-fuse reports libfuse `loads` (default: the pin)."""
    pin=(root/'scripts/deps/libfuse.version').read_text().strip()
    with tempfile.TemporaryDirectory(prefix='efs-summary-prefix-') as tmp:
        d = Path(tmp); (d/'scripts').mkdir(); (d/'bin').mkdir()
        prefix=d/'fuse'; lib=prefix/layout; (lib/'pkgconfig').mkdir(parents=True)
        (d/'Makefile').write_text('# mocked build and command enumeration\n')
        script=d/'scripts/make_test_summary.sh'; script.write_text(source)
        (d/'scripts/deps').mkdir(); (d/'scripts/deps/libfuse.version').write_text(pin+'\n')
        (d/'efs-fuse').write_text('#!/bin/sh\necho efs-fuse\necho "libfuse %s"\n' % (loads or pin)); (d/'efs-fuse').chmod(0o700)
        (d/'bin/pkg-config').write_text('#!'+sys.executable+'\nimport os\nprint("-L"+os.path.dirname(os.environ.get("PKG_CONFIG_PATH","/system/pkgconfig"))+" -lfuse3")\n')
        # The mock logs every call. A print-VAR call (the runner reads Makefile variables that way) answers a fault-unit
        # tree when MOCK_FU is set, else nothing (a Makefile without fault units); `make -n` prints one command, which with
        # MOCK_FU checks that the K416 exports reached the command.
        (d/'bin/make').write_text('#!'+sys.executable+'\n'
            'import os,sys,json\n'
            'a=sys.argv[1:]\n'
            'with open("make-calls.jsonl","a") as f: f.write(json.dumps(dict(args=a,pkg=os.environ.get("PKG_CONFIG_PATH"),ld=os.environ.get("LD_LIBRARY_PATH"),id=os.environ.get("EFS_GIT_ID")))+"\\n")\n'
            'v=[x for x in a if x.startswith("print-")]\n'
            'if v:\n'
            '    if os.environ.get("MOCK_FU"): print({"print-FAULT_UNITS_DIR":"tests/faults/units","print-CC":"mockcc","print-K416_CPPFLAGS":"-Iinclude"}[v[0]])\n'
            'elif "-n" in a: print(\'test "$K416_CC" = mockcc && test "$K416_CPPFLAGS" = -Iinclude\' if os.environ.get("MOCK_FU") else "true")\n')
        for tool in (d/'bin').iterdir(): tool.chmod(0o700)
        env=dict(os.environ,PATH=str(d/'bin')+os.pathsep+os.environ['PATH'], EFS_FUSE_PREFIX=str(prefix),EFS_BUILD_JOBS='2',EFS_TEST_JOBS='1',TMPDIR=str(d/'tmp'),**({'MOCK_FU':'1'} if fu else {}))
        env.pop('PKG_CONFIG_PATH',None);env.pop('LD_LIBRARY_PATH',None);env.pop('EFS_GIT_ID',None)
        if given: env['EFS_GIT_ID']=given  # the gate's parts set it for a tree with no .git
        r=subprocess.run(['bash',str(script)],env=env,capture_output=True,text=True,timeout=20)
        if loads:
            assert r.returncode==1,(r.stdout,r.stderr)
            assert 'loads libfuse %s, not the pinned %s' % (loads,pin) in (d/'summary.txt').read_text()
            return
        assert r.returncode==0,(layout,r.stdout,r.stderr)
        assert 'efs-fuse loads libfuse %s (pin %s' % (pin,pin) in (d/'libfuse.log').read_text()
        rows=[json.loads(x) for x in (d/'make-calls.jsonl').read_text().splitlines()]
        rows=[r for r in rows if not any(x.startswith('print-') for x in r['args'])]  # Makefile-variable reads, not builds
        assert len(rows)==(3 if fu else 2),rows
        if fu: assert any('tests/faults/units/test_raft' in x for x in rows[1]['args']),rows
        # One build id, pinned before the runner writes a file: an id the Makefile reads again between the build and
        # `make -n` turns "-dirty" there and every object is listed again.
        assert rows[0]['id'] and len({r['id'] for r in rows})==1,[r['id'] for r in rows]
        if given: assert rows[0]['id']==given,rows[0]
        for row in rows:
            assert row['pkg']==str(lib/'pkgconfig') and row['ld']==str(lib),(layout,row)
            flags=next(x for x in row['args'] if x.startswith('FUSE_LIBS='))
            assert '-L'+str(lib) in flags and '-Wl,-rpath,'+str(lib) in flags,(layout,flags)
        head((d/'summary.txt').read_text().splitlines()[0],1,0,0,'PASS')
        empty=subprocess.run(['bash',str(script)],env=dict(env,EFS_FUSE_PREFIX=''),capture_output=True,text=True,timeout=20)
        assert empty.returncode==1 and 'EFS_FUSE_PREFIX is empty' in (d/'summary.txt').read_text(),(empty.stdout,empty.stderr)


def check_store_scratch():
    # Run the real scheduler and probe with an external, symlinked TMPDIR.
    # Fail only the physical ancestor's directory fsync, as on ORCD.
    with tempfile.TemporaryDirectory(prefix='efs-probe-runner-') as name:
        d = Path(name)
        (d/'scripts').mkdir()
        shutil.copy(root/'scripts/probe_store_scratch.py', d/'scripts')
        (d/'tests').mkdir()
        scratch = d/'physical'/'scratch'
        scratch.mkdir(parents=True)
        alias = d/'scratch-link'
        alias.symlink_to(scratch, target_is_directory=True)
        (d/'cmds.txt').write_text('echo ran >> independent\necho ran >> dependent\nfalse\n')
        (d/'tests/budgets.tsv').write_text(
            'echo ran >> dependent\t5\t1\tfixture\ttest\tharness\tuses store\tstore-scratch\n'
            'false\t5\t1\tfixture\ttest\tharness\tproducer failure\tstore-scratch\n')
        inject = d/'inject'
        inject.mkdir()
        (inject/'sitecustomize.py').write_text(
            'import errno, os\n'
            'import stat\n'
            'original = os.fsync\n'
            'def fsync(fd):\n'
            '    if os.environ.get("REFUSE_ANCESTOR") and os.path.samestat(os.stat(os.environ["REFUSE_ANCESTOR"]), os.fstat(fd)):\n'
            '        raise OSError(errno.EINVAL, "injected ancestor refusal")\n'
            '    if not stat.S_ISDIR(os.fstat(fd).st_mode): original(fd)\n'
            'os.fsync = fsync\n')
        (d/'tmp').mkdir()
        # The probe takes the store root when one is set, else TMPDIR.
        for jobs, refuse, stores in ((1, True, False), (3, True, True), (1, False, False)):
            env = dict(os.environ, TMPDIR=str(d/'tmp' if stores else alias), PYTHONPATH=str(inject), EFS_TEST_JOBS=str(jobs))
            env.pop('EFS_STORE_ROOT', None)
            if stores:
                env['EFS_STORE_ROOT'] = str(alias)
            if refuse:
                env['REFUSE_ANCESTOR'] = str(scratch.parent)
            rc = subprocess.run([sys.executable, '-c', runner], cwd=d, env=env, timeout=10).returncode
            summary = (d/'summary.txt').read_text().splitlines()
            assert (d/'independent').read_text() == 'ran\n'
            (d/'independent').unlink()
            receipt = json.loads((d/'store-scratch.log').read_text())
            assert receipt['scratch'] == str(scratch.resolve()) and not list(scratch.glob('efs-store-probe-*'))
            if refuse:
                assert rc == 3 and not (d/'dependent').exists(), summary
                head(summary[0], 3, 0, 2, 'INCOMPLETE')
                assert receipt['operation'] == 'fsync directory' and receipt['errno'] == errno.EINVAL
                assert receipt['path'] == str(scratch.parent.resolve())
                assert all('store-scratch.log' in line for line in summary[1:])
            else:
                assert rc == 1 and (d/'dependent').read_text() == 'ran\n', summary
                head(summary[0], 3, 1, 0, 'FAIL')
                assert receipt['operation'] == 'complete' and (d/'tmp/fail-2.log').is_file()


check_store_scratch()

check_private_fuse_layout('lib64')
check_private_fuse_layout('lib')
check_private_fuse_layout('lib', loads='3.18.2')
check_private_fuse_layout('lib', given='0123456789ab')
check_private_fuse_layout('lib64', fu=True)  # the fault-unit block builds and exports; the command sees K416_CC

dirs = []
try:
    # R1 reproducer: a failure plus a SKIP must not exit 0.
    rc, s, d = run("exit 7\nprintf 'SKIP injected prerequisite\\n'\n"); dirs.append(d)
    assert rc == 1, rc
    head(s[0], 2, 1, 1, 'FAIL')
    f = s[1].split('\t')
    assert f[:3] == ['0', '7', 'exit 7'] and f[4] == 'tmp/fail-0.log', f
    assert s[2].startswith('NOTRUN\t1\t'), s

    # All pass, including a backslash-continued command.
    rc, s, d = run("true\necho one \\\n  two\nprintf 'ok\\n'\n"); dirs.append(d)
    assert rc == 0, rc
    head(s[0], 3, 0, 0, 'PASS')
    assert len(s) == 1, s
    assert not list(Path(d, 'tmp').iterdir()), 'a passing run left failure logs'

    # A pooled worker that raises (here: its failure log cannot be written)
    # must not vanish: without a verdict the command counts as failed.
    d = tempfile.mkdtemp(prefix='efs-summary-runner-'); dirs.append(d)
    Path(d, 'cmds.txt').write_text("exit 3\n")
    Path(d, 'tmp/fail-0.log').mkdir(parents=True)
    broken = subprocess.run([sys.executable, '-c', runner], cwd=d, timeout=60,
                            env=dict(os.environ, TMPDIR=str(Path(d, 'tmp')), EFS_TEST_JOBS='2'),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    lines = Path(d, 'summary.txt').read_text().splitlines()
    assert broken.returncode == 1 and 'IsADirectoryError' in broken.stdout.decode(), broken.stdout
    head(lines[0], 1, 1, 0, 'FAIL')
    assert 'did not complete or capture' in lines[1], lines

    # A failure keeps every output line, not only the last one.
    rc, s, d = run("true\nfor i in 1 2 3; do echo line$i; done; echo err >&2; exit 4\n"); dirs.append(d)
    assert rc == 1, rc
    head(s[0], 2, 1, 0, 'FAIL')
    f = s[1].split('\t')
    assert f[0] == '1' and f[1] == '4' and f[3] == 'err' and f[4] == 'tmp/fail-1.log', f
    log = Path(d, f[4]).read_text()
    assert all(x in log for x in ('line1', 'line2', 'line3', 'err', '# exit 4')), log

    # A timeout fails (status 124) and kills the command's children.
    rc, s, d = run("true\nsleep 30 & sleep 30; wait\n", timeout=1); dirs.append(d)
    assert rc == 1, rc
    head(s[0], 2, 1, 0, 'FAIL')
    f = s[1].split('\t')
    assert f[:2] == ['1', '124'], f
    assert 'TIMEOUT after 1s' in Path(d, f[4]).read_text()

    # Task D: declared long budgets may exceed the default only. An explicit
    # hard user timeout must still interrupt a command with a larger budget.
    rc,s,d=run('sleep 2\n',timeout=.1,budget_rows='sleep 2\t1200\t8\tendurance\n');dirs.append(d)
    assert rc==1 and s[1].split('\t')[1]=='124',s
    # Exercise the real timeout selection without a 900-second sleep.
    fn=next(n for n in ast.parse(runner).body if isinstance(n,ast.FunctionDef) and n.name=='run')
    selected=[]
    class Child:
        returncode=0
        def communicate(self,timeout):selected.append(timeout);return ('',None)
    env={}
    ns=dict(budget=lambda c:(1200,8),limit=900,os=types.SimpleNamespace(environ=env),
            subprocess=types.SimpleNamespace(Popen=lambda *a,**k:Child(),PIPE=-1,STDOUT=-2),text=lambda x:x)
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'<real runner timeout>','exec'),ns)
    assert ns['run']('true')==(0,'') and selected[-1]==1200
    env['EFS_TEST_CMD_TIMEOUT']='0.1';ns['limit']=.1
    assert ns['run']('true')==(0,'') and selected[-1]==.1

    # NOTRUN with everything passing is INCOMPLETE, never PASS.
    rc, s, d = run("true\necho 'NOTRUN: no RDMA device'\n"); dirs.append(d)
    assert rc == 3, rc
    head(s[0], 2, 0, 1, 'INCOMPLETE')
    assert s[1] == "NOTRUN\t1\techo 'NOTRUN: no RDMA device'\tNOTRUN: no RDMA device", s

    # A passing command whose PASS line has no NOTRUN/SKIP word is PASS (the reworded qualify line).
    rc, s, d = run("true\necho 'PASS test_qualify_rdma_live (RDMA gates run in part 5 on an RDMA host)'\n"); dirs.append(d)
    assert rc == 0, (rc, s)
    head(s[0], 2, 0, 0, 'PASS')
    # The old PASS line counts NOTRUN: its word is a mark, not a pass (red case).
    rc, s, d = run("true\necho 'PASS test_qualify_rdma_live (RDMA hardware runs NOTRUN here)'\n"); dirs.append(d)
    assert rc == 3, (rc, s)
    head(s[0], 2, 0, 1, 'INCOMPLETE')

    # Exit 77 is NOTRUN with the last output line as its reason, never PASS or FAIL.
    rc, s, d = run("true\necho first; echo 'K252: plain build'; exit 77\n"); dirs.append(d)
    assert rc == 3, (rc, s)
    head(s[0], 2, 0, 1, 'INCOMPLETE')
    assert s[1:] == ["NOTRUN\t1\techo first; echo 'K252: plain build'; exit 77\tK252: plain build"], s
    rc, s, d = run("exit 77\nexit 1\n"); dirs.append(d)
    assert rc == 1, (rc, s)
    head(s[0], 2, 1, 1, 'FAIL')
    assert s[2] == 'NOTRUN\t0\texit 77\texit 77', s

    # Only known host limits: COMPLETE, exit 0, counted HOSTLIMIT, marked in a fifth column.
    rc, s, d = run("true\necho 'NOTRUN: valgrind missing'\n"); dirs.append(d)
    assert rc == 0, rc
    head(s[0], 2, 0, 1, 'COMPLETE')
    assert ' HOSTLIMIT 1' in s[0], s
    assert s[1] == "NOTRUN\t1\techo 'NOTRUN: valgrind missing'\tNOTRUN: valgrind missing\thost limit", s
    # A host limit beside an unknown NOTRUN stays INCOMPLETE.
    rc, s, d = run("echo 'NOTRUN: valgrind missing'\necho 'NOTRUN: no RDMA device'\n"); dirs.append(d)
    assert rc == 3, rc
    head(s[0], 2, 0, 2, 'INCOMPLETE')

    # Successful mocked prerequisite-refusal controls must not label the
    # containing live sanitizer command unexecuted. Real missing-prerequisite
    # output above still produces INCOMPLETE; the runner rule is unchanged.
    tree = ast.parse((root/'tests/test_sanitizer_gate.py').read_text())
    classify = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and
                    n.name == 'check_runtime_probe_classification')
    ns = {'subprocess': subprocess}
    exec(compile(ast.Module(body=[classify], type_ignores=[]), '<sanitizer classification>', 'exec'), ns)
    with contextlib.redirect_stdout(io.StringIO()) as printed:
        ns['check_runtime_probe_classification']()
    report = printed.getvalue()
    assert report.strip(), report
    report_file = Path(d, 'sanitizer-control-report.txt')
    report_file.write_text(report)
    rc, s, d = run('cat ' + shlex.quote(str(report_file)) + '\n'); dirs.append(d)
    assert rc == 0, (rc, s, report)
    head(s[0], 1, 0, 0, 'PASS')

    # No commands at all is not a pass.
    rc, s, d = run("\n"); dirs.append(d)
    assert rc == 1, rc
    head(s[0], 0, 0, 0, 'FAIL')

    # Parallel pool: mixed outcomes are counted exactly as in a serial run,
    # every command runs exactly once with its own TMPDIR, the pool really
    # overlaps, and an EXCLUSIVE command (named shutdown) runs alone after it.
    cmds = ''.join('sleep 0.5; echo "%d $TMPDIR" >> ran.log\n' % i for i in range(6))
    cmds += "exit 5\necho 'NOTRUN: no device'\n"
    cmds += 'echo "shutdown $(wc -l < ran.log)" >> ran.log\n'
    started = time.time()
    rc, s, d = run(cmds, jobs=4); dirs.append(d)
    elapsed = time.time() - started
    assert rc == 1, rc
    head(s[0], 9, 1, 1, 'FAIL')
    assert s[1].split('\t')[:2] == ['6', '5'], s
    assert s[2].startswith('NOTRUN\t7\t'), s
    rows = Path(d, 'ran.log').read_text().splitlines()
    pooled = [r.split() for r in rows if not r.startswith('shutdown')]
    assert sorted(int(r[0]) for r in pooled) == list(range(6)), rows
    assert len({r[1] for r in pooled}) == 6 and all('/tmp/case-' in r[1] for r in pooled), rows
    assert rows[-1].split() == ['shutdown', '6'], rows  # alone, after every pooled case
    assert elapsed < 2.5, elapsed  # six 0.5 s cases on four workers, not 3 s serial
    assert len(Path(d, 'timings.tsv').read_text().splitlines()) == 10

    # These real gate names have strict setup clocks (8 s age window and
    # 90 s L0 prefill), a 3 s per-operation fault bound, or stop-progress
    # 5 s small-client stop / 3 s stalled-revoke clocks.
    # Drive the actual scheduler: all must wait until pooled I/O ends.
    cmds = 'sleep 0.2; touch pooled.done; echo pooled >> ran.log\n'
    for name in ('test_pack_dup_candidate', 'test_w166_authority', 'test_report_stepdown', 'test_stop_progress'):
        cmds += ('test -f pooled.done || exit 9; '
                 'echo "' + name + '" >> ran.log\n')
    rc,s,d=run(cmds,jobs=4);dirs.append(d)
    assert rc==0,(rc,s)
    assert Path(d,'ran.log').read_text().splitlines()==[
        'pooled','test_pack_dup_candidate','test_w166_authority','test_report_stepdown','test_stop_progress']

    # The second lane: a command that is neither LANE nor BESIDE runs first,
    # wherever the recipe lists it, and so does one that only mentions a lane
    # path or extends its name (the patterns are anchored). Then the lane's
    # commands run in series, in their own TMPDIR, while the BESIDE series
    # runs. The fifo only completes when a LANE and a BESIDE command are alive
    # together.
    def stub(name, body=''):
        return ('import os, sys, time\n' + body +
                'open("ran.log", "a").write("%s %%s\\n" %% os.environ["TMPDIR"])\n' % name)
    lane_cmds = ('python3 tests/test_read_proof_shutdown.py\n'
                 'python3 tests/test_opid_admission.py\n'
                 'python3 tests/test_shutdown_blocked_io.py\n')
    stubs = {'test_read_proof_shutdown': stub('test_read_proof_shutdown',
                                              'open("ran.log", "a").write(open("meet").read())\n'),
             'test_opid_admission': stub('test_opid_admission'),
             'test_shutdown_blocked_io': 'import os\nopen("meet", "w").write("test_shutdown_blocked_io %s\\n" % os.environ["TMPDIR"])\n',
             'test_opid_admission_x': stub('test_opid_admission_x')}
    cmds = (lane_cmds + 'python3 tests/test_opid_admission_x.py\n'
            'mkfifo meet; : tests/test_opid_admission.py; echo "test_stop_progress $TMPDIR" >> ran.log\n')
    rc,s,d=run(cmds,timeout=10,jobs=4,stubs=stubs);dirs.append(d)
    assert rc==0,(rc,s)
    rows=[l.split() for l in Path(d,'ran.log').read_text().splitlines()]
    assert [r[0] for r in rows]==['test_opid_admission_x','test_stop_progress','test_shutdown_blocked_io',
                                  'test_read_proof_shutdown','test_opid_admission'],rows
    assert [r[1].rpartition('/')[2] for r in rows]==['tmp','tmp','tmp','case-0','case-1'],rows

    # A lane command that fails, or times out, is a FAIL with its log, and the
    # commands after it and beside it still run.
    for body,code,mark,limit in (('print("lane broke"); sys.exit(1)\n','1','lane broke',10),
                                 ('time.sleep(30)\n','124','TIMEOUT after',1)):
        broken={'test_read_proof_shutdown':'import sys, time\n'+body,
                'test_opid_admission':stub('test_opid_admission'),
                'test_shutdown_blocked_io':stub('test_shutdown_blocked_io')}
        rc,s,d=run(lane_cmds,timeout=limit,jobs=4,stubs=broken);dirs.append(d)
        assert rc==1,(rc,s)
        head(s[0],3,1,0,'FAIL')
        f=s[1].split('\t')
        assert f[:2]==['0',code] and f[4]=='tmp/fail-0.log',f
        assert mark in Path(d,f[4]).read_text(),f
        assert sorted(l.split()[0] for l in Path(d,'ran.log').read_text().splitlines())==[
            'test_opid_admission','test_shutdown_blocked_io'],s

    # Explicit external scratch must stay external, including pool children.
    with tempfile.TemporaryDirectory(prefix='efs-summary-external-') as external:
        env=dict(os.environ,EFS_TEST_JOBS='2',TMPDIR=external)
        Path(d,'cmds.txt').write_text('echo "$TMPDIR" > external.txt\n')
        r=subprocess.run([sys.executable,'-c',runner],cwd=d,env=env,timeout=60)
        assert r.returncode==0
        assert Path(d,'external.txt').read_text().strip()==str(Path(external,'case-0'))

    # Budgets (tests/budgets.tsv, W160): the pool starts the largest budget
    # first, a command takes its declared slots (never more than the pool, so
    # a 3-slot command and two 1-slot commands share 4 workers while a second
    # 3-slot one waits), and a command past its budget is listed OVERBUDGET
    # with the status unchanged.
    d = tempfile.mkdtemp(prefix='efs-summary-runner-'); dirs.append(d)
    Path(d, 'tests').mkdir()
    Path(d, 'tests/budgets.tsv').write_text(
        'command\tbudget_s\tslots\treason\n'
        'sleep 1; echo "big-a $(date +%s.%N)" >> ran.log\t100\t3\tthree daemons\n'
        'sleep 1; echo "big-b $(date +%s.%N)" >> ran.log\t90\t3\tthree daemons\n'
        'sleep 0.5; echo "late $(date +%s.%N)" >> ran.log\t0.1\t1\t\n')
    cmds = ('echo "first $(date +%s.%N)" >> ran.log\n'            # recipe order: first, no budget
            'sleep 0.5; echo "late $(date +%s.%N)" >> ran.log\n'   # budget 0.1 s: OVERBUDGET
            'sleep 1; echo "big-b $(date +%s.%N)" >> ran.log\n'
            'sleep 1; echo "big-a $(date +%s.%N)" >> ran.log\n')
    Path(d, 'cmds.txt').write_text(cmds)
    env = dict(os.environ, EFS_TEST_JOBS='4')
    started = time.time()
    r = subprocess.run([sys.executable, '-c', runner], cwd=d, env=env, timeout=60)
    elapsed = time.time() - started
    s = Path(d, 'summary.txt').read_text().splitlines()
    assert r.returncode == 0, (r.returncode, s)
    head(s[0], 4, 0, 0, 'PASS')
    assert ' OVERBUDGET 1' in s[0], s[0]
    assert len(s) == 2 and s[1].split('\t')[:2] == ['OVERBUDGET', '1'] and s[1].split('\t')[3] == '0.1', s
    ends = {}
    for row in Path(d, 'ran.log').read_text().splitlines():
        name, at = row.split(); ends[name] = float(at)
    # big-a (budget 100) ends about 1 s before big-b (budget 90), which could
    # not start beside it on four workers; the 1-slot commands ran beside big-a.
    assert ends['big-b'] - ends['big-a'] > 0.7, ends
    assert ends['late'] < ends['big-b'] and ends['first'] < ends['big-b'], ends
    assert 1.9 < elapsed < 3.5, elapsed  # two 1 s commands in turn, not four workers at once
    tsv = Path(d, 'timings.tsv').read_text().splitlines()
    assert tsv[0] == 'index\tseconds\trc\tcommand\tbudget' and len(tsv) == 5, tsv
    assert {l.split('\t')[4] for l in tsv[1:]} == {'100', '90', '0.1', ''}, tsv
    # Overtime: over 3 times the budget AND more than 60 s above it, each side of both.
    rule = {}
    exec(next(l for l in runner.splitlines() if l.startswith('def overtime(')), rule)
    over = rule['overtime']
    assert over(90.1, 30) and not over(89.9, 30)      # 3 times (+60 is met)
    assert over(70.1, 10) and not over(69.9, 10)      # +60 (3 times is met)
    assert not over(500.0, None)
    # A passing overtime command is a failure line, the list goes on and is red
    # (the 60 s margin cut to 0.1 s for this run).
    assert runner.count('sec>b+60') == 1
    d = tempfile.mkdtemp(prefix='efs-summary-runner-'); dirs.append(d)
    Path(d, 'tests').mkdir(); Path(d, 'tmp').mkdir()
    Path(d, 'tests/budgets.tsv').write_text('command\tbudget_s\tslots\treason\nsleep 0.6\t0.1\t1\t\n')
    Path(d, 'cmds.txt').write_text('sleep 0.6\necho after > after\n')
    r = subprocess.run([sys.executable, '-c', runner.replace('sec>b+60', 'sec>b+0.1')], cwd=d,
                       env=dict(os.environ, EFS_TEST_JOBS='1'), timeout=60)
    s = Path(d, 'summary.txt').read_text().splitlines()
    assert r.returncode == 1 and ' FAIL 1 ' in s[0] and 'STATUS FAIL' in s[0] and 'OVERBUDGET' not in s[0], s
    assert len(s) == 2 and s[1].split('\t')[:3] == ['0', '0', 'sleep 0.6'], s
    assert s[1].split('\t')[3].startswith('FAIL overtime 0.') and s[1].split('\t')[3].endswith(' budget 0.1'), s
    assert Path(d, 'after').read_text() == 'after\n' and Path(d, 'tmp/fail-0.log').exists()
    # The pool runs listed lines in no order: a listed compile, archive or link of a file that is already there
    # would rewrite it under its readers, so the run is refused and nothing starts.
    for line, out in (('gcc -O3 -c -o built.o a.c', 'built.o'), ('gcc -O3 -o built built.o', 'built'),
                      ('ar rcs built.a a.o', 'built.a')):
        rc, s, d = run('touch ran\n' + line + '\n', files=[out]); dirs.append(d)
        assert rc == 1 and s[0].startswith('TOTAL 0 FAIL 1 NOTRUN 0 STATUS FAIL (') and out in s[0], (line, rc, s)
        assert not Path(d, 'ran').exists(), line
    # A line a test runs for itself (an output named by a shell variable, or a file not there yet) is no rebuild.
    rc, s, d = run('gcc --version -o "${bin:-absent2}" > /dev/null\ngcc --version -o absent > /dev/null\n', files=['built']); dirs.append(d)
    head(s[0], 2, 0, 0, 'PASS')
finally:
    if sys.exc_info()[0] is None:
        for d in dirs: shutil.rmtree(d, ignore_errors=True)
    else:
        print('kept failed runner fixtures: ' + ', '.join(dirs), file=sys.stderr)
print('make_test_summary runner: pass 0, failure 1, timeout 1, incomplete 3, empty 1, parallel pool exactly-once/TMPDIR/exclusive, second lane, budgets largest-first/slots/OVERBUDGET, full failure logs PASS')
