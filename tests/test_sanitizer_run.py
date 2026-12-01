#!/usr/bin/env python3
"""Scheduler regression for sanitizer gates, independent of host sanitizer runtimes."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from unittest.mock import patch

from sanitizer_run import nested_mount


gate = Path(__file__).resolve().with_name('sanitizer_check.sh')


def run_gate(d, mode, entries, **env):
    lst = d / ('list-' + mode + '-' + entries[0][0]); lst.write_text(''.join(f'{n}|{c}\n' for n, c in entries))
    e = dict(os.environ, EFS_SAN_LIST=str(lst), EFS_SAN_TIMEOUT='120',
             EFS_SAN_LOGDIR=str(d / ('logs-' + lst.name)), CC=os.environ.get('CC', 'cc'),
             EFS_SAN_ONLY='', EFS_SAN_RUN_JOBS='2', TMPDIR=str(d))
    e.update(env)
    r = subprocess.run(['bash', str(gate), mode], capture_output=True, text=True, env=e)
    return r.returncode, r.stdout

def check_mount_guard(d):
    root = (d / 'fixture with spaces').resolve()
    mounted = root / 'mount'
    mountinfo = d / 'mountinfo'
    encoded = str(mounted).replace(' ', r'\040')
    mountinfo.write_text(f'11 10 0:42 / {encoded} rw - fuse none rw\n')
    with patch('sanitizer_run.sys.platform', 'linux'):
        assert nested_mount(root, mountinfo) == mounted
        assert nested_mount(d / 'elsewhere', mountinfo) is None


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
    skipped.write_text("""import sys
print({
    'skip': 'NOTRUN: required fixture never executed',
    'prefixed': 'K36 recovery: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)',
    'leak': 'NOTRUN: independent ASan/LSan runtime probe: host refuses '
            'LeakSanitizer thread attachment; functional controls still run',
}[sys.argv[1]])
""")
    rc, out = run_gate(d, 'asan', [(n, f'{skipped} {n}') for n in ('skip', 'prefixed', 'leak')],
                       CC=str(cc_probe))
    assert rc == 1 and 'FAIL skip: entry reported NOTRUN' in out, (rc, out)
    assert 'FAIL prefixed: entry reported NOTRUN' in out and 'PASS leak' in out, (rc, out)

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
             EFS_SAN_TIMEOUT='12', TMPDIR=str(d))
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
    failed_scratch = Path((marker / 'test_deferred_close_route').read_text())
    assert failed_scratch.is_dir() and str(failed_scratch.parent) in result.stdout

    custom = d / 'custom.py'
    custom_root = d / 'unowned'
    custom_root.mkdir()
    custom.write_text("import os,sys; assert os.environ['FIXTURE_OVERRIDE'] == 'one=two'; "
                      "assert os.environ['TMPDIR'] == sys.argv[1]\n")
    rc, out = run_gate(d, 'asan', [('custom', f'TMPDIR={custom_root} FIXTURE_OVERRIDE=one=two '
                                            f'{custom} {custom_root}')],
                       CC=str(cc_probe), EFS_SAN_RUN_JOBS='2')
    assert rc == 0 and 'PASS custom' in out and custom_root.is_dir(), (rc, out)
    if shutil.which('timeout'):
        rc, out = run_gate(d, 'asan', [('short', '/bin/sleep 20'), ('clean', '/usr/bin/true')],
                           CC=str(cc_probe), EFS_SAN_TIMEOUT='0.1')
        assert rc == 1 and 'timeout after 0.1s' in out and 'PASS clean' in out, (rc, out)
    # Cancellation goes to the foreground gate PID, with the entry's process
    # group reaped and case evidence retained by the time it returns.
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
        interrupted_scratch = Path((marker / 'test_kv_mem_batch_work').read_text())
        assert interrupted_scratch.is_dir() and str(interrupted_scratch.parent) in out
    finally:
        if running.poll() is None:
            running.terminate()
            running.communicate(timeout=15)
    print('sanitizer scheduler: duplicate/missing refusal, two slots and serial barriers, '
          'report aggregation, timeout and cancellation PASS')

if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='efs-san-scheduler-') as work:
        check_mount_guard(Path(work))
        check_scheduler(Path(work))
