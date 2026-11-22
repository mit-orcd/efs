#!/usr/bin/env python3
"""Actual-case phase observer: quiet default, unchanged shape and failed observer isolation."""
from pathlib import Path
import ast, hashlib, importlib.util, inspect, json, os, socket, subprocess, sys, tempfile, threading, time
root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('phase_suite', root/'tests/posix/posix_suite.py')
suite = importlib.util.module_from_spec(spec); spec.loader.exec_module(suite)
tree = ast.parse((root/'tests/live/gc_reclamation.py').read_text())
node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'PosixPhaseCollector')
space = dict(Path=Path, threading=threading, tempfile=tempfile, socket=socket, time=time, json=json)
exec(compile(ast.Module(body=[node], type_ignores=[]), '<actual-collector>', 'exec'), space)
Collector = space['PosixPhaseCollector']
# Strip only diagnostic statements, including those nested in existing loops.
class StripPhases(ast.NodeTransformer):
    def visit_Expr(self, node):
        if (isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                and node.value.func.id == '_deep_phase'):
            return None
        return self.generic_visit(node)

# Compare the actual case operations with the original, pre-diagnostic baseline.
def shape(source, name="dir_deep_nesting"):
    module = ast.parse(source)
    fn = next(n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == name)
    fn = StripPhases().visit(fn)
    if name == 'names_crazy_dirs':
        # Only the two original loops gained an observer-only ordinal. Require
        # their exact form and prove the ordinal has no non-observer use before
        # restoring the old loop AST; retain every operation/assertion verbatim.
        loops = [n for n in fn.body if isinstance(n, ast.For)]
        assert len(loops) == 2
        for loop in loops:
            assert ast.dump(loop.target) == ast.dump(ast.parse('index, n = ()').body[0].targets[0])
            assert ast.dump(loop.iter) == ast.dump(ast.parse('enumerate(CRAZY_NAMES)', mode='eval').body)
            assert not any(isinstance(n, ast.Name) and n.id == 'index'
                           for stmt in loop.body + loop.orelse for n in ast.walk(stmt))
            loop.target = ast.Name(id='n', ctx=ast.Store())
            loop.iter = ast.Name(id='CRAZY_NAMES', ctx=ast.Load())
    # Python 3.12 adds type_params; this baseline has no generic parameters.
    if 'type_params' in fn._fields:
        assert not fn.type_params
        fn._fields = tuple(field for field in fn._fields if field != 'type_params')
    # Python 3.13 hides empty fields by default; retain the original AST schema.
    options = dict(include_attributes=False)
    if 'show_empty' in inspect.signature(ast.dump).parameters:
        options['show_empty'] = True
    return ast.dump(fn, **options)
# Canonical AST of actual b239dc7d case, excluding only observer calls.
assert hashlib.sha256(shape((root/'tests/posix/posix_suite.py').read_text()).encode()).hexdigest() == '1cdb1d66e21f56f3a1e03b878d8cfef6807168c7d04c026f70823b840d2357e7'
assert hashlib.sha256(shape((root/'tests/posix/posix_suite.py').read_text(), "names_crazy_dirs").encode()).hexdigest() == 'c76963682dc2fb2ce8341ed18441ee2cd99496ac7c59ad4c91581401ac057668'
# Negative controls ensure normalization cannot hide changed operations,
# assertions, loop input/order, or a newly operational observer ordinal.
names_source = ast.unparse(next(n for n in ast.parse((root/'tests/posix/posix_suite.py').read_text()).body
                               if isinstance(n, ast.FunctionDef) and n.name == 'names_crazy_dirs'))
names_shape = shape(names_source, 'names_crazy_dirs')
for old, new in [("b'y'", "b'z'"),
                 ("eq(os.listdir(sub), ['inner'],", "eq(os.listdir(sub), [],"),
                 ('enumerate(CRAZY_NAMES)', 'enumerate(reversed(CRAZY_NAMES))'),
                 ('os.mkdir(sub)', 'os.mkdir(sub + str(index))'),
                 ("os.unlink(os.path.join(sub, 'inner'))", "pass")]:
    assert old in names_source, old
    try:
        changed = shape(names_source.replace(old, new), 'names_crazy_dirs')
    except AssertionError:
        continue
    assert changed != names_shape, (old, new)
# The many-files diagnostic must preserve every original operation and budget.
class StripManyPhases(ast.NodeTransformer):
    def visit_Expr(self, node):
        if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == '_deep_phase':
            return None
        return self.generic_visit(node)
    def visit_If(self, node):
        node = self.generic_visit(node)
        return node if node.body else None
many_source = (root/'tests/posix/posix_suite.py').read_text()
many_fn = next(n for n in ast.parse(many_source).body if isinstance(n, ast.FunctionDef) and n.name == 'dir_many_files')
baseline = ast.parse('''@test
@budget(75)
def dir_many_files(d):
    n = 300
    for i in range(n):
        wr(os.path.join(d, "f%04d" % i), b"x")
    eq(len(os.listdir(d)), n, "many files listed")
    for i in range(n):
        os.unlink(os.path.join(d, "f%04d" % i))
    eq(len(os.listdir(d)), 0, "many files removed")
''').body[0]
assert ast.dump(StripManyPhases().visit(many_fn)) == ast.dump(baseline)
saved = dict(os.environ)
try:
    os.environ.pop('EFS_POSIX_PHASE_SOCKET', None)
    # TMPDIR, unless its Unix socket paths would pass the 107-byte sun_path limit.
    scratch = tempfile.gettempdir() if len(tempfile.gettempdir()) <= 48 else '/tmp'
    with tempfile.TemporaryDirectory(prefix='efs-phase-check-', dir=scratch) as temp:
        work = Path(temp)
        with Collector(work, False):
            assert suite.invoke(suite.dir_deep_nesting, str(work/'quiet')) == ('PASS', '')
        assert not (work/'posix-case-phases.log').exists()
        with Collector(work, True) as observer:
            os.environ.update(observer.environment(os.environ, 3))
            assert suite.invoke(suite.dir_deep_nesting, str(work/'traced')) == ('PASS', '')
        lines = (work/'posix-case-phases.log').read_text().splitlines()
        events = [dict(x.split('=', 1) for x in line.split()) for line in lines]
        assert [e['event'] for e in events] == ['setup', 'setup-complete', 'create',
                'leaf-write', 'leaf-read', 'recursive-cleanup', 'absence-check', 'case-complete']
        assert all(e['client'] == '3' and int(e['pid']) == os.getpid() for e in events)
        times = [int(e['mono_ns']) for e in events]; assert times == sorted(times)
        summary = json.loads((work/'posix-case-phases-summary.json').read_text())
        assert summary['received'] == summary['retained'] == 8 and not summary['errors']
        names_expected = ['setup', 'setup-complete', 'create-read-list']
        names_expected += ['%s-%02d' % (phase, i) for i in range(30)
                           for phase in ('mkdir', 'write-close', 'read-close', 'list')]
        names_expected += ['remove']
        names_expected += ['%s-%02d' % (phase, i) for i in range(30)
                           for phase in ('unlink', 'rmdir-retry')]
        names_expected += ['absence-check', 'case-complete']
        assert len(suite.CRAZY_NAMES) == 30 and len(names_expected) == 186
        # This complete-order control needs 186 retained records. The default
        # 128-record cap is still tested independently below, without changes.
        with Collector(work, True, limit=len(names_expected)) as observer:
            os.environ.update(observer.environment(os.environ, 3))
            assert suite.invoke(suite.names_crazy_dirs, str(work/'names-traced')) == ('PASS', '')
        observed = [dict(x.split('=', 1) for x in line.split()) for line in (work/'posix-case-phases.log').read_text().splitlines()]
        assert [e['event'] for e in observed] == names_expected
        assert all(e['test'] == 'names_crazy_dirs' and e['client'] == '3' for e in observed)
        assert all(int(e['pid']) == os.getpid() for e in observed)
        times = [int(e['mono_ns']) for e in observed]; assert times == sorted(times)
        summary = json.loads((work/'posix-case-phases-summary.json').read_text())
        assert summary['received'] == summary['retained'] == 186 and not summary['errors']
        assert not observer.path.exists() and not observer.thread.is_alive()
        # Exact completed batches distinguish create/write/close from listing
        # and deletion. A failure must not emit a successful batch marker.
        original_phase, original_wr = suite._deep_phase, suite.wr
        markers = []
        suite._deep_phase = lambda event, **kw: markers.append((event, kw['test_name']))
        try:
            assert suite.invoke(suite.dir_many_files, str(work/'many')) == ('PASS', '')
            expected = ['create-write-close'] + ['created-%03d' % i for i in range(25, 301, 25)] + ['list-created', 'unlink'] + ['unlinked-%03d' % i for i in range(25, 301, 25)] + ['list-empty', 'case-complete']
            assert markers == [(e, 'dir_many_files') for e in expected]
            markers.clear()
            calls = [0]
            failure = OSError(5, 'controlled many-files write')
            def fail_26(path, data):
                calls[0] += 1
                if calls[0] == 26: raise failure
                return original_wr(path, data)
            suite.wr = fail_26
            status, detail = suite.invoke(suite.dir_many_files, str(work/'many-failed'))
            assert status == 'FAIL' and 'controlled many-files write' in detail
            assert markers == [('create-write-close', 'dir_many_files'), ('created-025', 'dir_many_files')]
        finally:
            suite._deep_phase, suite.wr = original_phase, original_wr
        # No receiver, and a filled receiver queue, must never block or affect case bytes.
        os.environ['EFS_POSIX_PHASE_SOCKET'] = str(work/'absent')
        assert suite.invoke(suite.dir_deep_nesting, str(work/'absent-sink')) == ('PASS', '')
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as full:
            full.bind(str(work/'full'))
            os.environ['EFS_POSIX_PHASE_SOCKET'] = str(work/'full')
            start = time.monotonic()
            for _ in range(200): suite._deep_phase('queue-test')
            assert time.monotonic() - start < 2
            assert suite.invoke(suite.dir_deep_nesting, str(work/'full-sink')) == ('PASS', '')
        # Controlled leaf failure leaves its correct in-flight boundary; status preserved.
        with Collector(work, True) as observer:
            os.environ.update(observer.environment(os.environ, 4))
            original = suite.wr
            def failed_write(*args): raise OSError(5, 'controlled leaf IO')
            suite.wr = failed_write
            try:
                status, detail = suite.invoke(suite.dir_deep_nesting, str(work/'failed'))
                assert status == 'FAIL' and 'controlled leaf IO' in detail
            finally: suite.wr = original
        assert 'event=leaf-write ' in (work/'posix-case-phases.log').read_text().splitlines()[-1]
        assert not observer.path.exists() and not observer.thread.is_alive()
        with Collector(work, True) as observer:
            environment = observer.environment(os.environ, 6)
            result_path = work/'worker-result'
            result = subprocess.run([sys.executable, str(root/'tests/posix/posix_suite.py'),
                        '--worker', 'dir_deep_nesting', str(work/'worker-case'), str(result_path)],
                        env=environment, timeout=10, capture_output=True, text=True)
            assert result.returncode == 0 and result_path.read_text().startswith('PASS')
        worker_lines = (work/'posix-case-phases.log').read_text().splitlines()
        assert 'event=worker-entry ' in worker_lines[0] and 'event=case-complete ' in worker_lines[-1]
        # The retained observer limit applies even when the sender submits extra records.
        with Collector(work, True) as observer:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                submitted = 0; deadline = time.monotonic() + 2
                while submitted < 140:
                    try:
                        sender.sendto(b'bounded-test\n', str(observer.path)); submitted += 1
                    except OSError:
                        assert time.monotonic() < deadline
                        time.sleep(0.001)
        bound = json.loads((work/'posix-case-phases-summary.json').read_text())
        assert bound['received'] == 140 and bound['retained'] == 128
        # Execute the actual fixture's shutdown guard with a failing stop.
        outer = next(n for n in tree.body if isinstance(n, ast.Try) and n.finalbody)
        guard = next(n for n in outer.finalbody if isinstance(n, ast.Try) and
                     any(isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id == 'stop'
                         for x in ast.walk(n)))
        observer = Collector(work, True); observer.__enter__()
        def failed_stop(): raise RuntimeError('controlled daemon stop')
        try:
            exec(compile(ast.Module(body=[guard], type_ignores=[]), '<actual-shutdown>', 'exec'),
                 dict(stop=failed_stop, query_work_observer=observer, handles=[], sys=sys))
            raise AssertionError('stop exception suppressed')
        except RuntimeError as error:
            assert str(error) == 'controlled daemon stop'
        assert not observer.path.exists() and not observer.thread.is_alive()


        class FailedObserver:
            def __exit__(self, *args): raise OSError('controlled observer summary write')
        class ClosingHandle:
            def __init__(self, fail=False): self.closed=False; self.fail=fail
            def close(self):
                self.closed=True
                if self.fail:raise OSError('controlled handle close')
        for fails_stop in (True, False):
            first, second = ClosingHandle(), ClosingHandle()
            action=failed_stop if fails_stop else lambda: None
            try:
                exec(compile(ast.Module(body=[guard], type_ignores=[]), '<actual-shutdown>', 'exec'),
                     dict(stop=action,query_work_observer=FailedObserver(),handles=[first,second],sys=sys))
                raise AssertionError('cleanup failure suppressed without primary')
            except (RuntimeError, OSError) as error:
                assert str(error)==('controlled daemon stop' if fails_stop else 'controlled observer summary write')
            assert first.closed and second.closed
        first, second=ClosingHandle(True),ClosingHandle()
        try:
            exec(compile(ast.Module(body=[guard], type_ignores=[]), '<actual-shutdown>', 'exec'),
                 dict(stop=lambda:None,query_work_observer=None,handles=[first,second],sys=sys))
            raise AssertionError('handle failure suppressed')
        except OSError as error:assert str(error)=='controlled handle close'
        assert first.closed and second.closed

        print('actual deep60 operations unchanged; default quiet; ordered native observer phases; missing/full sink nonblocking; failed leaf phase/status and observer cleanup PASS')
finally:
    os.environ.clear(); os.environ.update(saved)
