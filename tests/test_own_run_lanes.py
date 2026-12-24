#!/usr/bin/env python3
"""Own-run planning, independent TCP lanes and whole-batch failure propagation."""
import importlib.util
import os
import select
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TCP = ('tcp-h01-live', 'k110-settled-tcp', 'tcp-h02', 'tcp-h03', 'tcp-h04',
       'tcp-h05', 'tcp-h06', 'tcp-h08', 'tcp-h14b', 'clean-stop')
RDMA = ('rdma-h01', 'rdma-h02', 'tcp-h03', 'rdma-h04', 'rdma-h05', 'rdma-h06',
        'rdma-h08', 'rdma-dirops', 'rdma-h14', 'rdma-k42-e2', 'owed-harnesses', 'k43-rdma-variant')
STUB = '''#!/usr/bin/env python3
import os, sys
from pathlib import Path
out = Path(sys.argv[3]); name = sys.argv[4]
if os.environ.get('PLAN_ONLY'):
    (out / ('planned-' + name)).write_text('planned')
    sys.exit(0)
expected = os.environ['EXPECTED'].split(',')
assert all((out / ('planned-' + n)).exists() for n in expected), 'execution preceded complete plan'
if sys.argv[5] == 'tcp' and 'tcp-h04' in expected:
    if name == 'tcp-h04':
        with open(out / 'long-ready', 'wb', buffering=0) as f: f.write(b'L')
        with open(out / 'short-ready', 'rb', buffering=0) as f: assert f.read(1) == b'S'
    elif name == 'tcp-h02':
        with open(out / 'long-ready', 'rb', buffering=0) as f: assert f.read(1) == b'L'
        with open(out / 'short-ready', 'wb', buffering=0) as f: f.write(b'S')
if os.environ.get('HOLD') and name in ('tcp-h04', 'tcp-h02'):
    # One write: two lanes share the pipe, and an unbuffered print() (PYTHONUNBUFFERED) sends word, number and newline
    # apart, which mixes them into "READYREADY  12 34".
    os.write(1, b'READY %d\\n' % os.getpid())
    with open(out / 'hold', 'rb') as f: f.read()
with (out / 'finished').open('a') as f: f.write(name + '\\n')
sys.exit(1 if name == os.environ.get('FAIL_GROUP') else 0)
'''

# files: the TCP list written into the runner's `set --` line instead of its own.
EXTRA = TCP + ('tcp-h99-extra',)
NO_LONG = tuple(n for n in TCP if n != 'tcp-h04')
for transport, failed, files in (('tcp', '', None), ('tcp', 'tcp-h04', None), ('tcp', 'tcp-h05', None),
                                 ('tcp', '', EXTRA), ('tcp', '', NO_LONG), ('rdma', '', None), ('tcp', 'timeout', None)):
    expected = files or (TCP if transport == 'tcp' else RDMA)
    with tempfile.TemporaryDirectory(prefix='efs-own-lanes-') as directory:
        work = Path(directory)
        scripts = work / 'scripts/evidence/x6'
        scripts.mkdir(parents=True)
        runner = scripts / 'own_runs.sh'
        shutil.copy2(ROOT / 'scripts/evidence/x6/own_runs.sh', runner)
        if files:
            text = runner.read_text()
            default = 'set -- ' + ' '.join(TCP) + ';;'
            assert text.count(default) == 1, 'the runner no longer sets the TCP list this test replaces'
            runner.write_text(text.replace(default, 'set -- ' + ' '.join(files) + ';;'))
        stub = scripts / 'run_cmds.sh'
        stub.write_text(STUB)
        stub.chmod(0o755)
        out = work / 'out'
        out.mkdir()
        for name in ('long-ready', 'short-ready', 'hold'):
            os.mkfifo(out / name)
        process = subprocess.Popen(['bash', str(runner), str(work), str(work), str(out), transport],
                                   env=dict(os.environ, EXPECTED=','.join(expected), FAIL_GROUP=failed, HOLD='1' if failed == 'timeout' else ''),
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                   start_new_session=True)
        if failed == 'timeout':
            # Both lanes acknowledge they are blocked before the real driver
            # enforces its deadline. No timing delay orders their startup.
            ready = b''
            pids = []
            try:
                while len(pids) < 2:
                    assert select.select([process.stdout], [], [], 2)[0], 'both lanes must become ready'
                    ready += os.read(process.stdout.fileno(), 4096)
                    pids = [int(line.split()[1]) for line in ready.splitlines() if line.startswith(b'READY ')]
                spec = importlib.util.spec_from_file_location('candidate_run', ROOT / 'scripts/candidate_run.py')
                driver = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(driver)
                assert set(pids).issubset(driver.descendants(process.pid)), pids
                assert driver.supervise(process, 0, out, set()) == ('timeout', -9)
                assert not any(driver.alive(pid) for pid in pids), pids
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.communicate()
            continue
        try:
            output, _ = process.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate()
            raise AssertionError('TCP command files cannot rendezvous: serial batch runner\n' + output)
        assert process.returncode == bool(failed), (transport, failed, process.returncode, output)
        finished = (out / 'finished').read_text().splitlines()
        assert sorted(finished) == sorted(expected), (transport, failed, finished)
        if transport == 'rdma' or files == NO_LONG:   # one lane: the given order
            assert finished == list(expected), finished
print('own runs: plan complete before execution; TCP files overlap; the lanes follow the given list; every file retained; either lane failure fails; RDMA ordered; real driver timeout retires both lanes PASS')
