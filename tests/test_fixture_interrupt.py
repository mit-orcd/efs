#!/usr/bin/env python3
"""Actual private fixture signal setup permits cleanup after background exec.
Also fuse_ok(): no FUSE reads False (NOTRUN), a test-named client that is not built exits with its path.
Also the transport of the tests RDMA batches name: TCP only when the run sets none, and a member on TCP refuses an
RDMA repetition."""
import ast, contextlib, io, os, re, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[1]
source = Path(os.environ.get('EFS_FIXTURE_SOURCE', root / 'tests/live/gc_reclamation.py')).read_text()
tree = ast.parse(source)
setup = []
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name == 'interrupt_fixture':
        setup.append(ast.get_source_segment(source, node))
    elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        call = node.value
        if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) and call.func.value.id == 'signal' and call.func.attr == 'signal':
            setup.append(ast.get_source_segment(source, node))
with tempfile.TemporaryDirectory(prefix='efs-fixture-interrupt-') as directory:
    for sig in (signal.SIGINT, signal.SIGTERM):
        ready = Path(directory) / ('ready-' + str(sig))
        cleaned = Path(directory) / ('cleaned-' + str(sig))
        # The ignored disposition models nohup/background shell exec; use the
        # fixture's real setup, not a duplicate implementation of its handlers.
        script = 'import signal,time\nfrom pathlib import Path\nsignal.signal(signal.SIGINT,signal.SIG_IGN)\n' + '\n'.join(setup)
        script += '\ntry:\n Path(' + repr(str(ready)) + ').touch()\n while True: time.sleep(.05)\nfinally:\n Path(' + repr(str(cleaned)) + ').touch()\n'
        proc = subprocess.Popen([sys.executable, '-c', script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 5
            while not ready.exists():
                assert proc.poll() is None and time.monotonic() < deadline, 'fixture did not become ready'
                time.sleep(.01)
            proc.send_signal(sig)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                raise AssertionError('background fixture ignored shutdown signal') from None
            assert cleaned.exists(), 'fixture skipped Python finally cleanup'
        finally:
            if proc.poll() is None:
                proc.kill(); proc.wait()
print('background fixture SIGINT/SIGTERM finally cleanup PASS')

sys.path[:0] = [str(root / 'tests'), str(root / 'scripts')]
import candidate_run as cr  # noqa: E402
import k33_daemons as k  # noqa: E402

assert [k.run_transport(e) for e in ({}, {'EFS_TRANSPORT': ''}, {'EFS_TRANSPORT': 'rdma'})] == ['tcp', 'tcp', 'rdma']
for name in ('ao_readdir_live', 'dir_ops_busy', 'k22_leader_admission', 'k22_snapshot_import', 'w130_dir_fault',
             'k114_false_cut', 'k120_flock_resend', 'k142_ordered_wait', 'k146_flock_release_retry',
             'k146_unlock_refused_window', 'k21_flock_admission', 'k226_lock_release_mounted', 'k226_waiter_owed_mounted',
             'k227_partial_unlock_mounted', 'k228_setlkw_open', 'k235_ofd_release_mounted'):
    text = (root / 'tests' / f'test_{name}.py').read_text()
    assert 'run_transport(' in text and not re.search(r'''(EFS_TRANSPORT['"\]]*|transport)\s*=\s*['"](tcp|rdma)''', text), name

os.environ.pop('EFS_TRANSPORT', None)  # the cases below say when a run asks for rdma

def proof(*said, batch=True):
    """What the fixture's own stop_all() prints for members whose logs say these lines."""
    with tempfile.TemporaryDirectory(prefix='efs-proof-') as d:
        c = object.__new__(k.Cluster)  # no daemon: only what stop_all() reads
        c.dir, c.ports, c.mount_logs, c.procs, c.held, c.notes = Path(d), dict.fromkeys(range(1, len(said) + 1)), [], {}, [], []
        c._wd_stop, c._cleanup_mounts = threading.Event(), lambda: None
        c.unmount_failures = []
        for i, line in enumerate(said, 1):
            (c.dir / f'n{i}.log').write_text(line + '\n')
        err = io.StringIO()
        if batch:
            os.environ['MEMBER_PROOF'] = '1'
        try:
            with contextlib.redirect_stderr(err):
                c.stop_all()
        finally:
            os.environ.pop('MEMBER_PROOF', None)
    return err.getvalue()

def stop_order():
    """stop_all() on stand-in members: (what happened, the processes)."""
    seen = []

    class Member:
        def __init__(self, i, code=None, hangs=False):
            self.i, self.code, self.hangs = i, code, hangs
        def poll(self): return self.code
        def send_signal(self, sig): seen.append(('signal', self.i, sig))
        def kill(self): seen.append(('kill', self.i)); self.hangs = False
        def wait(self, timeout=None):
            if self.hangs:
                raise subprocess.TimeoutExpired('efsd', timeout)
            seen.append(('wait', self.i, timeout is None or timeout <= 30 * k.SLOW))
            self.code = 0

    c = object.__new__(k.Cluster)
    c.procs = {1: Member(1, hangs=True), 2: Member(2), 3: Member(3, code=0)}  # 3 has already exited
    c.held, c.notes, c._wd_stop, c._cleanup_mounts = [], [], threading.Event(), lambda: None
    c.unmount_failures = []
    with tempfile.TemporaryDirectory() as d:
        c.dir, c.ports, c.mount_logs = Path(d), dict.fromkeys(c.procs), []
        # Synthetic members have no transport. Keep their proof separate from
        # actual daemon output consumed by the RDMA gate.
        capture = io.StringIO()
        with contextlib.redirect_stderr(capture):
            c.stop_all()
        if os.environ.get('MEMBER_PROOF'):
            assert capture.getvalue().splitlines() == [
                f'MEMBER-TRANSPORT-NONE n{i}.log' for i in (1, 2, 3)]
    return seen, c.procs

term = signal.SIGTERM
assert stop_order() == ([('signal', 1, term), ('signal', 2, term), ('kill', 1), ('wait', 1, True), ('wait', 2, True)], {})
print('fixture stop_all: every live member signalled before any wait, a hanging one killed, an exited one left PASS')

rdma, tcp = 'efsd: transport rdma: rdma on mlx5_0 (TCP carries setup)', 'efsd: transport tcp (EFS_TRANSPORT=tcp)'
assert cr.rep_unshown(proof(rdma, rdma), 'mlx5_0') == ''
assert 'transport tcp' in cr.rep_unshown(proof(rdma, tcp), 'mlx5_0')
print('test transport: TCP by default, the run\'s when set, a TCP member refuses an RDMA repetition PASS')

# A run that asks for rdma: stop_all itself fails a cluster that did not use it (a test that set TCP, or lost the setting).
def asked_rdma(*lines):
    os.environ['EFS_TRANSPORT'] = 'rdma'
    try:
        proof(*lines, batch=False)
    except AssertionError as e:
        return str(e)
    finally:
        del os.environ['EFS_TRANSPORT']
    return ''

auto = 'efsd: transport auto: rdma on mlx5_0 (TCP carries setup)'
assert asked_rdma(rdma, rdma) == ''
assert 'transport tcp' in asked_rdma(rdma, tcp)  # asked rdma, given tcp
assert 'transport auto' in asked_rdma(rdma, auto)
assert 'MEMBER-TRANSPORT-NONE' in asked_rdma(rdma, '')
os.environ['EFS_TRANSPORT'] = 'rdma'
try:
    proof(rdma, tcp)  # a batch runner (MEMBER_PROOF) does not switch the failure off
    raise SystemExit('a TCP member passed an rdma batch repetition')
except AssertionError:
    pass
del os.environ['EFS_TRANSPORT']
print('test transport: rdma asked and not given fails the test itself PASS')

def answer(fuse, client):
    os.access, shutil.which, k.FUSE = (lambda *a: fuse), (lambda name: name if fuse else None), client
    try:
        return k.fuse_ok()
    except SystemExit as e:
        return e.code

built, absent = Path(__file__), k.root / 'tests/faults/never-built-client'
assert answer(False, absent) is False and answer(False, built) is False
assert answer(True, built) is True
assert answer(True, absent) == f'SETUP: {absent} is not built'
k.root = Path('/nonexistent')  # the default client itself absent: a server-only tree still skips
assert answer(True, k.root / 'efs-fuse') is False
print('fuse_ok: missing FUSE and a missing named client told apart PASS')
