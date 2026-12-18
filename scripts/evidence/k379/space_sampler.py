"""Serial adapter for space_return.measure. The caller owns the mount and schedule."""
if __package__:
    from .space_return import available_bytes, measure, number
else:
    from space_return import available_bytes, measure, number


class SpaceSampler:
    """Bind a planned series to one target and run.

    Supply statvfs(target), monotonic_ns() and identity(target). The last
    must independently observe (run, mount instance) each time. Use a stable
    target such as a held directory descriptor. A path alone cannot detect
    an unmount/remount between identity probes. Call from one thread.
    """

    def __init__(self, target, *, run, mount, post_count, statvfs, monotonic_ns, identity,
                 read_placement, opening):
        if not all(isinstance(s, str) and s.strip() for s in (run, mount)):
            raise ValueError('missing run or mount')
        self._target = target
        self._expected = (run, mount)
        self._count = number(post_count, 'post_count', 1)
        self._statvfs = statvfs
        self._clock = monotonic_ns
        self._identity = identity
        self._placement = read_placement
        self._opening = opening
        self._origin = None
        self._rows = []
        self._failed = False
        self._last_ns = 0

    @property
    def rows(self):
        """Copies of all attempts including errors, in call order."""
        return [row.copy() for row in self._rows]

    def _check_identity(self):
        if self._identity(self._target) != self._expected:
            raise ValueError('run or mount identity changed or missing')

    def _stamp(self, value):
        stamp = number(value, 'monotonic timestamp')
        if stamp < self._last_ns:
            raise ValueError('clock regression')
        self._last_ns = stamp
        return stamp

    def mark_truncated(self, end_ns):
        """Supply the timestamp captured at the last successful truncate return."""
        if self._failed or len(self._rows) != 2 or self._origin is not None:
            self._failed = True
            raise ValueError('unexpected truncate marker')
        self._failed = True
        self._check_identity()
        self._origin = self._stamp(end_ns)
        self._failed = False

    def sample(self, phase):
        """Record one before, filled or post call. An error invalidates the series."""
        if self._failed:
            raise ValueError('series already failed')
        self._failed = True
        seq = len(self._rows)
        expected = ('before', 'filled')[seq] if seq < 2 else 'post'
        if phase != expected or seq >= self._count + 2 or (seq >= 2 and self._origin is None):
            raise ValueError('unexpected phase or missing truncate marker')
        run, mount = self._expected
        row = dict(run=run, mount=mount, seq=seq, phase=phase, rc=-1)
        self._rows.append(row)
        try:
            self._check_identity()
            row['placement_start_ns'] = self._stamp(self._clock())
            row['placement'] = self._placement()
            row['placement_end_ns'] = self._stamp(self._clock())
            self._check_identity()
            row['start_ns'] = self._stamp(self._clock())
            try:
                result = self._statvfs(self._target)
            except Exception:
                # A second failure must not replace the original statvfs error.
                try:
                    row['end_ns'] = self._stamp(self._clock())
                except Exception as clock_error:
                    row['clock_error'] = repr(clock_error)
                raise
            try:
                row['end_ns'] = self._stamp(self._clock())
            except Exception as clock_error:
                # Keep the returned counters as untimed, uncredited evidence.
                row['clock_error'] = repr(clock_error)
                row['f_bavail'] = result.f_bavail
                row['f_frsize'] = result.f_frsize
                raise
            self._check_identity()
            row['f_bavail'] = result.f_bavail
            row['f_frsize'] = result.f_frsize
            available_bytes(row)
        except Exception as exc:
            row['error'] = repr(exc)
            raise
        row['rc'] = 0
        self._failed = False

    def result(self):
        if self._failed or self._origin is None:
            raise ValueError('failed series or missing truncate marker')
        run, mount = self._expected
        return measure(self.rows, run=run, mount=mount, truncate_end_ns=self._origin,
                       post_count=self._count, opening=self._opening)
