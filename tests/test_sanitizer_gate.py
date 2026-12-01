#!/usr/bin/env python3
"""Self-test for `make tsan-check` / `make asan-check` (tests/sanitizer_check.sh, F1).

A racy fixture makes the tsan gate FAIL with its report shown, a clean
threaded one PASS; a heap overflow, a signed-overflow UB and (where
LeakSanitizer can run) a leak make the asan gate FAIL; a failing test FAILs
without any report; an empty selection FAILs; a compiler that cannot build a
sanitized program gives NOTRUN exit 3; VAR=value prefixes reach the entry
and a .py entry runs under python3 with the harness switch set. Fixtures
are prebuilt here and named through EFS_SAN_LIST, so no tree is built.
"""
from pathlib import Path
import os, platform, shlex, shutil, subprocess, sys, tempfile, time

# Probe classification must not turn sanitizer findings or arbitrary errors
# into a host-limit verdict. Exercise this before any host-limited live gates.
def check_runtime_probe_classification():
    import contextlib
    import io
    from unittest.mock import patch
    from sanitize_env import asan_runtime_available
    fatal = ('LeakSanitizer has encountered a fatal error.\n'
             'Could not attach to thread 123 (errno 1).\n')
    def invoke(rc, output):
        with patch('subprocess.run', side_effect=[
                subprocess.CompletedProcess(['cc'], 0),
                subprocess.CompletedProcess(['probe'], rc, '', output)]):
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                result = asan_runtime_available()
            return result, printed.getvalue()
    assert invoke(0, '') == (True, '')
    available, message = invoke(1, fatal)
    assert not available and 'NOTRUN: independent ASan/LSan runtime probe' in message
    for output in ('ordinary failure', fatal.replace('(errno 1)', '(errno 3)'),
                   fatal + 'ERROR: AddressSanitizer: heap-buffer-overflow',
                   fatal + 'ERROR: LeakSanitizer: detected memory leaks',
                   fatal + 'runtime error: signed integer overflow'):
        try:
            invoke(1, output)
        except subprocess.CalledProcessError:
            pass
        else:
            raise AssertionError('probe masked an error: ' + output)
    for error in (subprocess.CalledProcessError(1, ['cc']),
                  subprocess.TimeoutExpired(['probe'], 30)):
        with patch('subprocess.run', side_effect=error):
            try:
                asan_runtime_available()
            except type(error):
                pass
            else:
                raise AssertionError('probe masked compiler failure/timeout')
    print('sanitizer probe classification PASS: explicit attach refusal is a host limit; findings, errors and timeouts fail')

check_runtime_probe_classification()

root = Path(__file__).resolve().parents[1]
gate = root / 'tests/sanitizer_check.sh'
cc = shlex.split(os.environ.get('CC', 'cc'))

RACE = r'''
#include <pthread.h>
#include <stdio.h>
static int counter;
static void *inc(void *a) { (void)a; for (int i = 0; i < 100000; i++) counter++; return 0; }
int main(void) { pthread_t a, b; pthread_create(&a, 0, inc, 0); pthread_create(&b, 0, inc, 0);
    pthread_join(a, 0); pthread_join(b, 0); printf("%d\n", counter); return 0; }
'''
CLEAN = r'''
#include <pthread.h>
#include <stdio.h>
static int counter; static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static void *inc(void *a) { (void)a; for (int i = 0; i < 1000; i++) { pthread_mutex_lock(&mu); counter++; pthread_mutex_unlock(&mu); } return 0; }
int main(void) { pthread_t a, b; pthread_create(&a, 0, inc, 0); pthread_create(&b, 0, inc, 0);
    pthread_join(a, 0); pthread_join(b, 0); printf("%d\n", counter); return 0; }
'''
OVERFLOW = r'''
#include <stdlib.h>
#include <string.h>
/* The size is opaque so UBSan's object-size check (gcc) does not fire
 * first and the overflow reaches AddressSanitizer. */
int main(int argc, char **argv) { (void)argv; volatile size_t sz = 16; char *p = malloc(sz);
    volatile char *v = p; v[sz + argc - 1] = 1; int r = v[sz + argc - 1]; free(p); return r != 1; }
'''
UB = r'''
#include <limits.h>
#include <stdio.h>
int main(int argc, char **argv) { (void)argv; volatile int x = INT_MAX; x += argc; printf("%d\n", x); return 0; }
'''
LEAK = r'''
#include <stdlib.h>
#include <string.h>
static void *volatile keep; /* gcc 15 -O1 elides a malloc whose pointer only reaches a plain dead store */
int main(void) { char *p = malloc(48); memset(p, 1, 48); keep = p; keep = 0; return 0; }
'''
ENVCHK = r'''
#include <stdlib.h>
#include <string.h>
int main(void) { const char *v = getenv("EFS_SAN_FIXTURE_ENV"); return v && !strcmp(v, "1") ? 0 : 4; }
'''
FAILING = 'int main(void) { return 5; }\n'
# A Python harness: it must see the mode's switch (tests/sanitize_env.py).
DRIVER = '''
import os, sys
want = {'tsan': 'EFS_TEST_TSAN', 'asan': 'EFS_TEST_SANITIZE'}[sys.argv[1]]
sys.exit(0 if os.environ.get(want) == '1' else 7)
'''


def build(d, name, src, flags):
    c = d / (name + '.c'); c.write_text(src)
    r = subprocess.run(cc + ['-g', '-O1', '-pthread', *flags, str(c), '-o', str(d / name)],
                       capture_output=True, text=True)
    return (d / name) if r.returncode == 0 else None


def run_gate(d, mode, entries, **env):
    lst = d / ('list-' + mode + '-' + entries[0][0]); lst.write_text(''.join(f'{n}|{c}\n' for n, c in entries))
    e = dict(os.environ, EFS_SAN_LIST=str(lst), EFS_SAN_TIMEOUT='120',
             EFS_SAN_LOGDIR=str(d / ('logs-' + lst.name)), CC=os.environ.get('CC', 'cc'))
    e.update(env)
    r = subprocess.run(['bash', str(gate), mode], capture_output=True, text=True, env=e)
    return r.returncode, r.stdout


def check_scheduler(d):
    """Use controlled processes to exercise the gate even without a sanitizer runtime."""
    fakebin = d / 'bin'
    fakebin.mkdir()
    cc_probe = fakebin / 'probe-cc'
    cc_probe.write_text('#!/bin/sh\nfor out; do :; done\n'
                        'printf "#!/bin/sh\\nexit 0\\n" > "$out"\nchmod +x "$out"\n')
    cc_probe.chmod(0o755)
    rc, out = run_gate(d, 'asan', [('dup', '/usr/bin/true'), ('dup', '/usr/bin/true')],
                       CC=str(cc_probe))
    assert rc == 1 and 'duplicate catalogue entry dup' in out, (rc, out)
    rc, out = run_gate(d, 'asan', [('known', '/usr/bin/true')], CC=str(cc_probe),
                       EFS_SAN_ONLY='known missing')
    assert rc == 1 and 'unknown selected entries: missing' in out and 'PASS known' not in out, (rc, out)

    skipped = d / 'skipped.py'
    skipped.write_text("print('NOTRUN: required fixture never executed')\n")
    rc, out = run_gate(d, 'asan', [('skip', str(skipped))], CC=str(cc_probe))
    assert rc == 1 and 'entry reported NOTRUN' in out, (rc, out)

    buildtree = d / 'tree'
    (buildtree / 'tests').mkdir(parents=True)
    nm = fakebin / 'nm'
    nm.write_text('#!/bin/sh\nprintf "__asan_init\\n"\n')
    nm.chmod(0o755)
    for name in ('efsd', 'efs-fuse', 'libefs.a'):
        path = buildtree / name
        path.touch()
        path.chmod(0o755)
    marker = d / 'markers'
    marker.mkdir()
    synthetic = """
import os, sys
from pathlib import Path
import subprocess, time

state = Path(os.environ['EFS_TEST_SCHED_MARKERS'])
scratch = Path(os.environ['TMPDIR'])
cache = Path(os.environ['EFS_TEST_HARNESS_CACHE'])
assert cache.is_dir()
name = Path(__file__).stem
(state / name).write_text(str(scratch))
if os.environ.get('EFS_TEST_SCHED_CANCEL'):
    # The driver reaps the child after a process-group termination.
    import signal
    proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(100)'])
    cancelling = False
    def stop(*_args):
        global cancelling
        cancelling = True
    signal.signal(signal.SIGTERM, stop)
    (state / 'ready').touch()
    while not cancelling:
        time.sleep(.01)
    proc.wait(timeout=3)
    (state / 'cancelled').touch()
    raise SystemExit(17)
elif name == 'test_kv_mem_batch_work':
    other = state / 'test_deferred_close_route'
    until = time.monotonic() + 2
    if os.environ['EFS_SAN_RUN_JOBS'] == '2':
        while not other.exists() and time.monotonic() < until:
            time.sleep(.01)
        assert other.exists(), 'audited peer did not overlap'
        assert other.read_text() != str(scratch)
    else:
        assert not other.exists(), 'serial mode overlapped'
    (state / 'first-done').touch()
elif name == 'test_deferred_close_route':
    (state / 'second-done').touch()
    if os.environ.get('EFS_TEST_SCHED_REPORTS'):
        for option, line in (('ASAN_OPTIONS','==9==ERROR: AddressSanitizer: fixture'),
                             ('UBSAN_OPTIONS','runtime error: fixture')):
            prefix = os.environ[option].split()[0].split('=', 1)[1]
            Path(prefix + '.9').write_text(line + chr(10))
elif name == 'test_query_disk_io':
    # A serial barrier follows the two audited entries in the ASan list.
    assert (state / 'first-done').exists() and (state / 'second-done').exists()
"""
    for name in ('test_kv_mem_batch_work.py', 'test_deferred_close_route.py',
                 'test_query_disk_io'):
        script = buildtree / 'tests' / name
        script.write_text(synthetic if name.endswith('.py') else '#!/usr/bin/env python3\n' + synthetic)
        script.chmod(0o755)
    cmd = ['bash', str(gate), 'asan']
    e = dict(os.environ, PATH=str(fakebin) + os.pathsep + os.environ['PATH'],
             CC=str(cc_probe), EFS_SAN_LIST='', EFS_SAN_BUILD=str(buildtree),
             EFS_SAN_ONLY='kv_mem_batch_work deferred_close_route query_dirty_ascending',
             EFS_SAN_LOGDIR=str(d / 'scheduled-logs'), EFS_TEST_SCHED_MARKERS=str(marker),
             EFS_SAN_TIMEOUT='12')
    e.pop('EFS_TEST_HARNESS_CACHE', None)
    e.pop('EFS_TEST_SCHED_CANCEL', None)
    e.pop('EFS_TEST_SCHED_REPORTS', None)
    # Preserve any external sanitizer knobs for the real tests below.
    e.update(ASAN_OPTIONS='', UBSAN_OPTIONS='')
    for workers in ('2', '1'):
        for file in marker.iterdir():
            file.unlink()
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15,
                                env=dict(e, EFS_SAN_RUN_JOBS=workers))
        assert result.returncode == 0 and 'VERDICT: PASS (3 run' in result.stdout, result.stdout + result.stderr
        assert not Path((marker / 'test_kv_mem_batch_work').read_text()).exists()
    for file in marker.iterdir():
        file.unlink()
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=15,
                            env=dict(e, EFS_SAN_RUN_JOBS='2', EFS_TEST_SCHED_REPORTS='1'))
    assert result.returncode == 1 and '1 AddressSanitizer errors, 1 UBSan errors' in result.stdout, result
    assert 'PASS query_dirty_ascending' in result.stdout, result
    assert len(list((d / 'scheduled-logs').glob('entries-*'))) == 3

    custom = d / 'custom.py'
    custom.write_text("import os; assert os.environ['FIXTURE_OVERRIDE'] == 'one=two'\n")
    rc, out = run_gate(d, 'asan', [('custom', f'FIXTURE_OVERRIDE=one=two {custom}')],
                       CC=str(cc_probe), EFS_SAN_RUN_JOBS='2')
    assert rc == 0 and 'PASS custom' in out, (rc, out)
    if shutil.which('timeout'):
        rc, out = run_gate(d, 'asan', [('short', '/bin/sleep 20'), ('clean', '/usr/bin/true')],
                           CC=str(cc_probe), EFS_SAN_TIMEOUT='0.1')
        assert rc == 1 and 'timeout after 0.1s' in out and 'PASS clean' in out, (rc, out)
    # Cancellation goes to the foreground gate PID, with the entry's process
    # group and scratch namespace gone by the time it returns.
    running = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env=dict(e, EFS_SAN_RUN_JOBS='1', EFS_TEST_SCHED_CANCEL='1'))
    try:
        until = time.monotonic() + 5
        while not (marker / 'ready').exists() and running.poll() is None and time.monotonic() < until:
            time.sleep(.01)
        assert (marker / 'ready').exists()
        running.terminate()
        out, err = running.communicate(timeout=13)
        assert running.returncode == 143 and 'uncompleted entries' in out, (out, err)
        assert (marker / 'cancelled').exists()
        assert not Path((marker / 'test_kv_mem_batch_work').read_text()).exists()
    finally:
        if running.poll() is None:
            running.terminate()
            running.communicate(timeout=15)
    print('sanitizer scheduler: duplicate/missing refusal, two slots and serial barriers, '
          'report aggregation, timeout and cancellation PASS')

def lsan_possible():
    if platform.system() != 'Linux':
        return False
    try:
        return int(Path('/proc/sys/kernel/yama/ptrace_scope').read_text()) < 2
    except OSError:
        return True


with tempfile.TemporaryDirectory(prefix='efs-san-gate-') as td:
    d = Path(td)
    check_scheduler(d)
    rc, out = run_gate(d, 'nomode', [('x', '/usr/bin/true')])
    assert rc == 2, (rc, out)

    # A compiler that cannot build a sanitized program -> NOTRUN exit 3, never 0.
    for mode in ('tsan', 'asan'):
        rc, out = run_gate(d, mode, [('x', '/usr/bin/true')], CC='/bin/false')
        assert rc == 3 and out.startswith(f'NOTRUN: {mode} runtime missing'), (mode, rc, out)
    print('sanitizer gate: missing-runtime refusal control PASS (expected exit 3)')

    notrun = []
    for mode, flags in (('tsan', ['-fsanitize=thread']), ('asan', ['-fsanitize=address,undefined'])):
        clean = build(d, 'clean-' + mode, CLEAN, flags)
        if clean is None or subprocess.run([str(clean)], capture_output=True).returncode != 0:
            notrun.append(mode)
            continue
        failing = build(d, 'failing-' + mode, FAILING, flags)
        envchk = build(d, 'envchk-' + mode, ENVCHK, flags)
        drv = d / 'drv.py'; drv.write_text(DRIVER)

        rc, out = run_gate(d, mode, [('clean', str(clean)), ('env', f'EFS_SAN_FIXTURE_ENV=1 {envchk}'),
                                     ('driver', f'{drv} {mode}')])
        assert rc == 0 and 'PASS clean' in out and 'PASS env' in out and 'PASS driver' in out \
            and 'VERDICT: PASS (3 run, 0 failed' in out, (mode, rc, out)
        rc, out = run_gate(d, mode, [('failing', str(failing)), ('clean', str(clean))])
        assert rc == 1 and 'FAIL failing: test rc=5' in out and 'PASS clean' in out \
            and 'VERDICT: FAIL (2 run, 1 failed' in out, (mode, rc, out)
        rc, out = run_gate(d, mode, [('clean', str(clean))], EFS_SAN_ONLY='nothing')
        assert rc == 1 and 'VERDICT: FAIL (no entries selected)' in out, (mode, rc, out)
        print(f'sanitizer gate ({mode}): clean, env prefix and .py driver PASS; failing test and empty selection FAIL PASS')

        if mode == 'tsan':
            race = build(d, 'race', RACE, flags)
            rc, out = run_gate(d, mode, [('race', str(race)), ('clean', str(clean))])
            assert rc == 1 and 'FAIL race: ' in out and 'ThreadSanitizer reports' in out and 'PASS clean' in out, (rc, out)
            assert 'WARNING: ThreadSanitizer: data race' in out and 'inc' in out, 'report not shown: ' + out
            print('sanitizer gate (tsan): racy fixture -> FAIL with the report, clean sibling PASS')
        else:
            over = build(d, 'overflow', OVERFLOW, ['-fsanitize=address'])  # UBSan's object-size check must not get there first
            ub = build(d, 'ub', UB, flags)
            rc, out = run_gate(d, mode, [('overflow', str(over)), ('ub', str(ub)), ('clean', str(clean))])
            assert rc == 1 and 'FAIL overflow: 1 AddressSanitizer errors' in out, (rc, out)
            assert 'FAIL ub: 1 UBSan errors' in out and 'PASS clean' in out and 'VERDICT: FAIL (3 run, 2 failed' in out, out
            assert 'heap-buffer-overflow' in out, 'report not shown: ' + out
            print('sanitizer gate (asan): heap overflow and signed overflow -> FAIL with the report, clean sibling PASS')
            if lsan_possible():
                leak = build(d, 'leak', LEAK, flags)
                # This negative control must enable the check it tests even
                # when the surrounding host gate explicitly excludes LSan.
                # The kernel policy alone does not prove the runtime works.
                rc, out = run_gate(d, mode, [('leak', str(leak))], ASAN_OPTIONS='detect_leaks=1')
                if rc == 3:
                    print('sanitizer gate: LeakSanitizer fixture NOTRUN (runtime probe failed)')
                else:
                    assert rc == 1 and 'FAIL leak: 1 LeakSanitizer reports' in out and 'malloc' in out, (rc, out)
                    print('sanitizer gate (asan): leaking fixture -> FAIL (LeakSanitizer) PASS')
            else:
                print('sanitizer gate: LeakSanitizer fixture NOTRUN (unsupported platform or ptrace policy); '
                      'the AddressSanitizer and UBSan cases above ran')
    if notrun:
        print('sanitizer gate: real fixtures NOTRUN for %s (this compiler cannot build or run a sanitized program)' % ', '.join(notrun))
print('sanitizer gate self-test PASS')
