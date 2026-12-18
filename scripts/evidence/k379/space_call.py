"""K379C adapter for caller-held descriptors and Python OS/time operations."""
if __package__:
    from .space_fixture import checked_trial
    from .space_return import number
else:
    from space_fixture import checked_trial
    from space_return import number


def observe(directory, handles, *, run, mount, identity, offsets_ns, os_api, time_api,
            payload, read_placement, opening, filled_delay_ns=0):
    """Supply os and time interfaces and an independent identity(directory)
    returning (run, mount instance). Keep all descriptors held throughout.
    The result is the unmodified checked trial, including identities and rows.
    """
    def done(operation, *args):
        if operation(*args) is not None:
            raise ValueError('unexpected sync or truncate return')
        return 0

    last = 0

    def now():
        nonlocal last
        stamp = number(time_api.monotonic_ns(), 'clock')
        if stamp < last:
            raise ValueError('clock regression')
        last = stamp
        return stamp

    def wait_until(deadline):
        while True:
            remaining = deadline - now()
            if remaining <= 0:
                return
            try:
                time_api.sleep(remaining / 1_000_000_000)
            except InterruptedError:
                continue

    return checked_trial(directory, handles, run=run, mount=mount, identity=identity,
                         fstat=os_api.fstat, statvfs=os_api.fstatvfs, pwrite=os_api.pwrite,
                         fsync=lambda fd: done(os_api.fsync, fd),
                         ftruncate=lambda fd, size: done(os_api.ftruncate, fd, size),
                         monotonic_ns=now, offsets_ns=offsets_ns, wait_until=wait_until,
                         payload=payload, read_placement=read_placement, opening=opening,
                         filled_delay_ns=filled_delay_ns)
