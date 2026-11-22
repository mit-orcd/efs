"""Bounded, payload-free summaries for the opt-in readdir phase observer.

This parser does not launch tests, authorize writes, or infer acceptance.
A future manifest-owned collector must independently enforce lease and lifetime.
"""
OPERATIONS = ('writer.open', 'writer.write', 'writer.__exit__', 'reader.listdir')
FIELDS = {'op', 'count', 'errors', 'total_ns', 'max_ns'}


class Summary:
    def __init__(self):
        self.operations = {}
        self.invalid = 0
        self.received = 0
        self.overflow = False

    def add(self, data):
        # Stop processing after a fixed budget, including malformed messages.
        # Retain no raw datagrams, arbitrary keys or unbounded counters.
        if self.received == 128:
            self.overflow = True
            return
        self.received += 1
        try:
            if not isinstance(data, bytes) or len(data) > 512:
                raise ValueError('message bounds')
            words = data.decode('ascii').split()
            if len(words) != 6 or words[0] != 'readdirop':
                raise ValueError('message shape')
            pairs = [word.split('=', 1) for word in words[1:]]
            if any(len(pair) != 2 for pair in pairs):
                raise ValueError('field shape')
            fields = dict(pairs)
            if set(fields) != FIELDS:
                raise ValueError('fields')
            op = fields.pop('op')
            if op not in OPERATIONS:
                raise ValueError('operation')
            if any(not value.isascii() or not value.isdecimal() for value in fields.values()):
                raise ValueError('unsigned decimal fields required')
            row = {key: int(value) for key, value in fields.items()}
            if (row['count'] not in (10, 20, 30, 40) or
                    not 0 <= row['errors'] <= row['count'] or
                    not 0 <= row['max_ns'] <= row['total_ns'] <= 90 * 10**9 or
                    row['total_ns'] > row['count'] * row['max_ns']):
                raise ValueError('aggregate bounds')
            previous = self.operations.get(op)
            if previous and any(row[key] < previous[key] for key in row):
                raise ValueError('regressing aggregate')
            self.operations[op] = row
        except (ValueError, UnicodeError):
            self.invalid += 1

    def result(self):
        return {
            'operations': {op: dict(row) for op, row in self.operations.items()},
            'received_datagrams': self.received,
            'invalid_datagrams': self.invalid,
            'datagram_budget_exceeded': self.overflow,
            'interpretation': 'Cumulative completed-call lower bounds; nonblocking messages may be lost. Missing data does not identify a stuck syscall or establish acceptance.',
        }


class Collector:
    """Private bounded socket receiver; owns no process, mount or test fixture.

    Stop receiving after 128 datagrams or context exit. Always inspect overflow,
    errors and missing aggregates before interpreting results. The caller owns
    suite identity, observer PYTHONPATH, lease checks and process-group lifetime.
    """
    def __enter__(self):
        import pathlib
        import socket
        import tempfile
        import threading
        self.summary = Summary()
        self.error = None
        self.temp = tempfile.TemporaryDirectory(prefix='efs-readdir-phase-', dir='/tmp')
        self.address = str(pathlib.Path(self.temp.name) / 'phase.sock')
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.stop = threading.Event()
        try:
            self.socket.bind(self.address)
            self.socket.settimeout(0.05)
            self.thread = threading.Thread(target=self._receive, daemon=True)
            self.thread.start()
        except BaseException:
            self.socket.close()
            self.temp.cleanup()
            raise
        return self

    def _receive(self):
        import socket
        # One extra datagram detects overflow; never retain or parse a flood.
        # A bounded final drain preserves summaries already queued at suite exit.
        remaining = 129
        while remaining:
            try:
                data = self.socket.recv(513)
            except socket.timeout:
                if self.stop.is_set():
                    return
                continue
            except OSError as exc:
                self.error = type(exc).__name__
                return
            remaining -= 1
            self.summary.add(data)

    def __exit__(self, *args):
        self.stop.set()
        try:
            self.thread.join()  # at most129 immediate receives then50ms timeout
        finally:
            self.socket.close()
            self.temp.cleanup()

    def result(self):
        if self.thread.is_alive():
            raise RuntimeError('read summary only after collector closure')
        return dict(self.summary.result(), receive_error=self.error)
