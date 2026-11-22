"""Opt-in, bounded phase datagrams for one full coverage round; no syscall hooks."""
import os
from pathlib import Path
import socket
import tempfile
import threading
import time

CASE = 'dir_deep_nesting'
PHASES = ('worker-entry', 'setup', 'setup-complete', 'create', 'leaf-write',
          'leaf-read', 'recursive-cleanup', 'absence-check', 'case-complete')
MAX_RECORDS = 32
MAX_BYTES = 512
MAX_DATAGRAMS = 4096


def metadata():
    return dict(enabled=True, mode='deep-phase-only', host='efs1', service='coverage',
                environment={}, acceptance='attribution-only', rounds=1)


class Summary:
    def __init__(self, case=CASE, phases=PHASES, max_records=MAX_RECORDS):
        self.case, self.phases, self.max_records = case, phases, max_records
        self.records = []
        self.invalid = self.overflow = self.ignored_other_case = 0

    def add(self, data):
        try:
            if len(data) > MAX_BYTES:
                raise ValueError('oversize')
            pairs = [word.split('=', 1) for word in data.decode('ascii').split()]
            fields = dict(pairs)
            if len(fields) != len(pairs) or not 0 < len(fields['test']) <= 128:
                raise ValueError('identity')
            event = fields['event']
            if not 0 < len(event) <= 64:
                raise ValueError('event length')
            row = dict(event=event, pid=int(fields['pid']),
                       worker=int(fields['worker']), mono_ns=int(fields['mono_ns']))
            if not (0 < row['pid'] < 2**31 and 0 < row['worker'] < 2**31
                    and 0 < row['mono_ns'] < 2**63):
                raise ValueError('range')
            if event != 'spawned' and row['pid'] != row['worker']:
                raise ValueError('worker identity')
            if fields['test'] != self.case:
                self.ignored_other_case += 1
                return
            if event not in ('spawned',) + self.phases:
                raise ValueError('phase')
            if len(self.records) < self.max_records:
                self.records.append(row)
            else:
                self.overflow += 1
        except (ValueError, KeyError, UnicodeError, TypeError):
            self.invalid += 1

    def result(self):
        # Join by explicit spawn.worker, never the parent's pid or arrival order.
        spawns = [r for r in self.records if r['event'] == 'spawned']
        joined = len(spawns) == 1
        worker = spawns[0]['worker'] if joined else None
        rows = [r for r in self.records if r['event'] != 'spawned']
        joined = joined and all(r['worker'] == worker for r in rows)
        intervals = []
        ordered_rows = sorted(rows, key=lambda r: self.phases.index(r['event']))
        ordered = (len({r['event'] for r in rows}) == len(rows) and
                   all(a['mono_ns'] <= b['mono_ns'] for a, b in zip(ordered_rows, ordered_rows[1:])))
        if joined and ordered:
            for before, after in zip(self.phases, self.phases[1:]):
                a = [r for r in rows if r['event'] == before]
                b = [r for r in rows if r['event'] == after]
                # Missing/duplicate endpoints or reversed clocks are unknown.
                if len(a) == len(b) == 1 and a[0]['mono_ns'] <= b[0]['mono_ns']:
                    intervals.append(dict(start=before, end=after,
                                          duration_ns=b[0]['mono_ns']-a[0]['mono_ns']))
        # The parent emits spawned only AFTER Popen returns; the child may
        # already have entered. This measures only the post-Popen marker gap,
        # never total process startup, and arrival order is irrelevant.
        entry = [r for r in rows if r['event'] == 'worker-entry']
        reason = ('missing_spawn' if not spawns else
                  'ambiguous_spawn' if len(spawns) != 1 else
                  'worker_identity_mismatch' if not joined else
                  'missing_worker_entry' if not entry else
                  'duplicate_worker_entry' if len(entry) != 1 else
                  'invalid_worker_phase_order' if not ordered else
                  'spawn_marker_after_worker_entry' if spawns[0]['mono_ns'] > entry[0]['mono_ns'] else
                  None)
        startup = dict(status='unknown' if reason else 'measured', reason=reason,
                       start='spawned', end='worker-entry',
                       scope='post-Popen parent marker to worker entry; not total process startup',
                       duration_ns=None if reason else entry[0]['mono_ns']-spawns[0]['mono_ns'])
        return dict(records=self.records, invalid_datagrams=self.invalid,
                    overflow_records=self.overflow, ignored_other_case_datagrams=self.ignored_other_case, worker=worker if joined else None,
                    intervals=intervals, phase_order_valid=ordered, phase_order_scope='worker-events-only',
                    startup=startup, interpretation='Only paired phase intervals are measured; '
                    'missing datagrams or last received phase do not prove a stuck syscall.')


class Collector:
    """Owns only a private temp-dir socket and a receive thread, never a process."""
    summary_factory = Summary
    mode = 'deep-phase-only'
    def __enter__(self):
        if any(value for key, value in os.environ.items() if key == 'PYTHONPATH'
               or key == 'EFS_POSIX_PHASE_SOCKET'
               or (key.startswith('EFS_') and ('_PROF' in key or '_OBS' in key))):
            raise ValueError('phase-only mode requires no inherited observer/profiler')
        self.summary = self.summary_factory()
        self.received = 0
        self.error = None
        self.anchor = dict(wall_ns=time.time_ns(), mono_ns=time.monotonic_ns())
        self.temp = tempfile.TemporaryDirectory(prefix='efs-deep-phase-')
        self.address = str(Path(self.temp.name) / 'phase.sock')
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        try:
            self.socket.bind(self.address)
            self.socket.settimeout(.05)
            self.stop = threading.Event()
            self.thread = threading.Thread(target=self.receive, daemon=True)
            self.thread.start()
        except BaseException:
            self.socket.close()
            self.temp.cleanup()
            raise
        self.env = dict(os.environ, EFS_POSIX_PHASE_SOCKET=self.address,
                        EFS_POSIX_PHASE_CLIENT='phase-only')
        return self

    def receive(self):
        # A bounded final drain handles queued datagrams after suite exit.
        drain = self.summary.max_records
        while self.received < MAX_DATAGRAMS:
            if self.stop.is_set():
                drain -= 1
                if drain < 0:
                    break
            try:
                data = self.socket.recv(MAX_BYTES + 1)
            except socket.timeout:
                if self.stop.is_set():
                    break
                continue
            except OSError as exc:
                self.error = type(exc).__name__
                break
            self.received += 1
            self.summary.add(data)

    def __exit__(self, *args):
        self.stop.set()
        self.thread.join()  # recv is bounded by 50 ms, final drain by max_records
        self.socket.close()
        self.temp.cleanup()

    def result(self):
        return dict(self.summary.result(), anchor=self.anchor,
                    received_datagrams=self.received,
                    receive_limit_reached=self.received == MAX_DATAGRAMS,
                    collector_error=self.error, mode=self.mode,
                    acceptance='attribution-only')
