"""Supervise the sanitizer gate's selected entries and retain their reports."""
from collections import deque
import itertools
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time


# Exact catalogue commands. Each harness reads source/dependencies in the
# build tree and writes generated sources and binaries inside TemporaryDirectory.
# Their local stubs/controlled inputs need no daemon, port, process census, or
# external I/O workload. Other entries are full barriers, even if they are units.
AUDITED = frozenset([
    'kv_mem_batch_work|tests/test_kv_mem_batch_work.py',
    'deferred_close_route|tests/test_deferred_close_route.py',
    'readindex_pair|tests/test_readindex_pair.py',
    'raft_ack_window|tests/test_raft_ack_window.py',
    'host_outbox|tests/test_host_outbox.py',
    'rdma_handler_alignment|tests/test_rdma_handler_alignment.py',
    'stage_evict_lru|tests/test_stage_evict_lru.py',
    'address_parser|tests/test_address_parser.py --sanitize',
    'rollup_allocation_failure|tests/test_rollup_allocation_failure.py --sanitize',
    'applied_interval|tests/test_applied_interval.py',
    'host_inbox|tests/test_host_inbox.py',
    'k206_namespace_size|tests/test_k206_namespace_size.py',
    'opendir_authority_errno|tests/test_opendir_authority_errno.py',
    'permission_groups|tests/test_permission_groups.py',
    'session_combined_group|tests/test_session_combined_group.py',
    'write_gate_refusal|tests/test_write_gate_refusal.py',
    'u1_refusal_error|tests/test_u1_refusal_error.py',
    'k170_replay_refusal|tests/test_k170_replay_refusal.py',
    'k171_reclaim_count|tests/test_k171_reclaim_count.py',
    'append_lock_per_inode|tests/test_append_lock_per_inode.py',
    'raft|tests/test_raft',
    'slot_flush_node_move|tests/test_slot_flush_node_move.py',
    'slot_flush_node_move_third|tests/test_slot_flush_node_move.py moved_third',
    'flush_foreign_put_fail|tests/test_flush_foreign_put_fail.py',
    'flush_foreign_put_fail_stall|tests/test_flush_foreign_put_fail.py I J',
    'flush_foreign_put_fail_own|tests/test_flush_foreign_put_fail.py own',
] + [f'put_window_callers_{case}|tests/test_put_window_callers.py {case}'
     for case in ('ok', 'fail', 'retired', 'drain', 'nomem', 'fetch', 'fetch_retired', 'exits')])
EXPECTED = {'asan': 159, 'tsan': 151}
ASSIGNMENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')
NOTRUN = re.compile(rb'^(?:[^:\r\n]+: )?NOTRUN(?=[: \t(]|$)')
OPTIONAL_LEAK_PROBE = (b'NOTRUN: independent ASan/LSan runtime probe: host refuses '
                       b'LeakSanitizer thread attachment; functional controls still run')
PATTERNS = {
    'tsan': [('ThreadSanitizer reports', re.compile(rb'^WARNING: ThreadSanitizer:'))],
    'asan': [('AddressSanitizer errors', re.compile(rb'^==\d+==ERROR: AddressSanitizer')),
             ('LeakSanitizer reports', re.compile(rb'^==\d+==ERROR: LeakSanitizer')),
             ('UBSan errors', re.compile(rb'runtime error:'))],
}


def select(lines, only, expected):
    entries = {}
    for line in lines.splitlines():
        if not line or line.startswith('#'):
            continue
        name, sep, cmd = line.partition('|')
        if not sep or not re.fullmatch(r'[A-Za-z0-9_.-]+', name) or not cmd.split():
            raise ValueError(f'invalid catalogue entry {line!r}')
        if name in entries:
            raise ValueError(f'duplicate catalogue entry {name}')
        entries[name] = cmd
    if expected is not None and len(entries) != expected:
        raise ValueError(f'expected {expected} catalogue entries, found {len(entries)}')
    if only:
        if len(set(only)) != len(only):
            raise ValueError('duplicate selected entry')
        missing = set(only) - entries.keys()
        if missing:
            if len(missing) == len(only):
                raise ValueError('no entries selected')
            raise ValueError('unknown selected entries: ' + ', '.join(sorted(missing)))
    selected = [(name, cmd) for name, cmd in entries.items() if not only or name in only]
    if not selected:
        raise ValueError('no entries selected')
    return selected


def entry_command(cmd, mode, prefix, scratch, lsan, fixture):
    env = dict(os.environ)
    words = iter(cmd.split())
    assignments = {}
    for word in words:
        if not ASSIGNMENT.match(word):
            break
        key, value = word.split('=', 1)
        assignments[key] = value
    else:
        raise ValueError('entry has no command')
    env.update(assignments)
    # A custom serial fixture can deliberately name its own scratch root.
    # It owns this override and gate cleanup never visits it.
    if not fixture or 'TMPDIR' not in assignments:
        env['TMPDIR'] = str(scratch)
    # Imports can read a shared bytecode cache without generating one.
    env.setdefault('PYTHONDONTWRITEBYTECODE', '1')
    if mode == 'tsan':
        # KV/Raft/session crash children start threads after fork. The lock
        # detector also aborts on the efs-fuse inode stripe set (W138); its
        # stack dump deadlocks in libtsan/glibc. Data race detection stays on.
        # tests/tsan.supp: K343, a TSD destructor run by a cancelled worker's unwind inside read().
        supp = Path(__file__).with_name('tsan.supp')
        env['TSAN_OPTIONS'] = (f'log_path={prefix}.tsan halt_on_error=0 die_after_fork=0 '
                               f'detect_deadlocks=0 exitcode=66 suppressions={supp} ' + os.getenv('TSAN_OPTIONS', ''))
        env['EFS_TEST_TSAN'] = '1'
    else:
        # The slow-fsync interposer for test_pump_logging loads before libasan.
        env['ASAN_OPTIONS'] = (f'log_path={prefix}.asan {lsan} detect_stack_use_after_return=1 '
                               'verify_asan_link_order=0 exitcode=66 ' + os.getenv('ASAN_OPTIONS', ''))
        env['UBSAN_OPTIONS'] = (f'log_path={prefix}.ubsan print_stacktrace=1 halt_on_error=1 '
                                'exitcode=67 ' + os.getenv('UBSAN_OPTIONS', ''))
        env.update(EFS_TEST_SANITIZE='1', EFS_SANITIZE='1')
    program = ['python3', word] if word.endswith('.py') else [word]
    return program + list(words), env


def kill_group(pid, signum):
    try:
        os.killpg(pid, signum)
        return True
    except ProcessLookupError:
        return False


class Entry:
    def __init__(self, name, cmd, mode, logs, scratch, lsan, wrapper, fixture):
        self.name = name
        self.prefix = logs / name
        self.out = logs / (name + '.out')
        self.mode = mode
        self.start = time.monotonic()
        scratch.mkdir()
        command, env = entry_command(cmd, mode, self.prefix, scratch, lsan, fixture)
        with self.out.open('xb') as out:
            # Run timeout itself as leader. It and its descendants stay in the
            # group's scope, including when timeout owns a running command.
            self.proc = subprocess.Popen(wrapper + command, env=env, stdout=out,
                                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         start_new_session=True)

    def report(self, rc, timeout):
        if rc in (124, 137, -signal.SIGKILL):
            reasons = [f'timeout after {timeout}s']
        else:
            reasons = []
        if kill_group(self.proc.pid, signal.SIGKILL):
            reasons.append('entry left running processes')
        counts = dict.fromkeys((label for label, _ in PATTERNS[self.mode]), 0)
        report_paths = []
        for suffix in ('tsan', 'asan', 'ubsan'):
            report_paths.extend(sorted(self.prefix.parent.glob(f'{self.name}.{suffix}.*')))
        first = None
        tail = []
        notrun = False
        for path in [*report_paths, self.out]:
            last = deque(maxlen=5)
            with path.open('rb') as stream:
                for line in stream:
                    last.append(line)
                    for label, pattern in PATTERNS[self.mode]:
                        if pattern.search(line):
                            counts[label] += 1
                            if first is None:
                                first = path
                    # A separate leak capability probe used by some harnesses
                    # can skip its leak-only subcheck and still run the entry.
                    verdict_line = line.rstrip(b'\r\n')
                    if NOTRUN.match(verdict_line) and not (
                            self.mode == 'asan' and verdict_line == OPTIONAL_LEAK_PROBE):
                        notrun = True
            if path == self.out:
                tail = last
        reasons.extend(f'{count} {label}' for label, count in counts.items() if count)
        if rc and not reasons:
            reasons.append(f'test rc={rc if rc > 0 else 128 - rc}')
        if notrun:
            reasons.append('entry reported NOTRUN')
        elapsed = int(time.monotonic() - self.start)
        if not reasons:
            print(f'PASS {self.name} ({elapsed}s)', flush=True)
            return True
        print(f'FAIL {self.name}: {", ".join(reasons)} ({elapsed}s)')
        if first is not None:
            print(f'--- {first}')
            with first.open('rb') as stream:
                for line in itertools.islice(stream, 40):
                    print(line.decode(errors='replace'), end='')
        for line in tail:
            print(line.decode(errors='replace'), end='')
        sys.stdout.flush()
        return False


def supervise(selected, audited, jobs, mode, logs, scratch, lsan, wrapper, timeout, fixture):
    running = []
    done = set()
    failed = 0
    interrupted = None

    def stop(signum, _frame):
        nonlocal interrupted
        interrupted = signum

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        # Consecutive audited entries may share two slots. Drain both before
        # each serial entry, and finish each serial entry before launching more.
        for parallel, group in itertools.groupby(selected, key=lambda entry: '|'.join(entry) in audited):
            width = jobs if parallel else 1
            pending = iter(group)
            while not interrupted:
                while len(running) < width and not interrupted:
                    item = next(pending, None)
                    if item is None:
                        break
                    name, cmd = item
                    prefix = scratch / str(len(done) + len(running))
                    try:
                        running.append(Entry(name, cmd, mode, logs, prefix, lsan, wrapper, fixture))
                    except (OSError, ValueError) as err:
                        print(f'FAIL {name}: cannot start entry: {err}', flush=True)
                        done.add(name)
                        failed += 1
                if not running:
                    break
                for entry in list(running):
                    rc = entry.proc.poll()
                    if rc is not None:
                        failed += not entry.report(rc, timeout)
                        running.remove(entry)
                        done.add(entry.name)
                if running:
                    time.sleep(0.01)
            if interrupted:
                break
    finally:
        # TERM lets live drivers use their cleanup paths before the same ten
        # second grace as timeout -k 10. Always reap our own children.
        for entry in running:
            kill_group(entry.proc.pid, interrupted or signal.SIGTERM)
        deadline = time.monotonic() + 10
        while running:
            for entry in running:
                entry.proc.poll()
            if (not any(kill_group(entry.proc.pid, 0) for entry in running)
                    or time.monotonic() >= deadline):
                break
            time.sleep(0.05)
        for entry in running:
            kill_group(entry.proc.pid, signal.SIGKILL)
            entry.proc.wait()
        for sig, old_handler in previous.items():
            signal.signal(sig, old_handler)
    return done, failed, interrupted


def nested_mount(root, mountinfo=Path('/proc/self/mountinfo')):
    """Check bind mounts as well as device boundaries on Linux."""
    root = root.resolve()
    if sys.platform.startswith('linux'):
        for line in mountinfo.read_text().splitlines():
            encoded = line.split()[4]
            decoded = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), encoded)
            mounted = Path(decoded)
            if mounted == root or root in mounted.parents:
                return mounted
    else:
        if root.is_mount():
            return root
        for directory, children, _ in os.walk(root, followlinks=False):
            for child in children:
                path = Path(directory) / child
                if path.is_mount():
                    return path
    return None


def main():
    mode, logdir, owned, timeout, lsan, *wrapper = sys.argv[1:]
    started = time.monotonic()
    fixture = bool(os.getenv('EFS_SAN_LIST'))
    scratch = None
    logs = logdir
    try:
        jobs = os.getenv('EFS_SAN_RUN_JOBS', '2')
        if jobs not in ('1', '2'):
            raise ValueError('EFS_SAN_RUN_JOBS must be 1 or 2')
        expected = None if fixture else EXPECTED[mode]
        selected = select(sys.stdin.read(), os.getenv('EFS_SAN_ONLY', '').split(), expected)
        logs = Path(tempfile.mkdtemp(prefix='entries-', dir=logdir))
        # Use a short, separate scratch root so live Unix socket path limits
        # are not coupled to the length of a user-supplied EFS_SAN_LOGDIR.
        scratch = Path(tempfile.mkdtemp(prefix='es.'))
        if not fixture and 'EFS_TEST_HARNESS_CACHE' not in os.environ:
            cache = scratch / 'harness-cache'
            cache.mkdir()
            os.environ['EFS_TEST_HARNESS_CACHE'] = str(cache)
        audited = frozenset() if fixture else AUDITED
        done, failed, interrupted = supervise(selected, audited, int(jobs), mode, logs,
                                              scratch, lsan, wrapper, timeout, fixture)
    except (OSError, ValueError) as err:
        if str(err) == 'no entries selected':
            print('VERDICT: FAIL (no entries selected)')
        else:
            retained = f'; scratch in {scratch}' if scratch is not None else ''
            print(f'VERDICT: FAIL ({err}; logs in {logs}{retained})')
        return 1
    elapsed = int(time.monotonic() - started)
    if interrupted or done != {name for name, _ in selected}:
        print(f'VERDICT: FAIL (uncompleted entries, {len(done)}/{len(selected)} run; '
              f'logs in {logs}; scratch in {scratch})')
        return 128 + interrupted if interrupted else 1
    if failed:
        print(f'VERDICT: FAIL ({len(done)} run, {failed} failed, {elapsed}s; '
              f'logs in {logs}; scratch in {scratch})')
        return 1
    cleanup = [scratch, Path(logdir)] if owned == '1' else [scratch]
    try:
        for directory in cleanup:
            mounted = nested_mount(directory)
            if mounted is not None:
                raise OSError(f'owned directory contains a mount at {mounted}')
        for directory in cleanup:
            shutil.rmtree(directory)
    except OSError as err:
        print(f'VERDICT: FAIL (cleanup: {err}; logs in {logs}; scratch in {scratch})')
        return 1
    print(f'VERDICT: PASS ({len(done)} run, 0 failed, {elapsed}s)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
