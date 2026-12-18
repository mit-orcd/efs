"""Injected operations for space_trial. No file creation or ownership transfer."""
if __package__:
    from .space_return import number
else:
    from space_return import number

SIZE = 4 << 20


def callbacks(target, handles, *, fstat, pwrite, fsync, ftruncate, payload):
    """Bind eight held, empty fixture descriptors to a single trial.

    Caller guarantees membership on target and keeps descriptors open.
    pwrite returns a byte count. Sync and truncate adapters return integer
    zero on success. All adapters may raise. No retry after a partial fill.
    """
    fds = tuple(number(fd, 'descriptor') for fd in handles)
    if len(fds) != 8 or len(set(fds)) != 8:
        raise ValueError('need eight distinct handles')
    original = None
    started = False

    def snapshot(size):
        inos = []
        for fd in fds:
            st = fstat(fd)
            if number(st.st_size, 'size') != size:
                raise ValueError('unexpected file size')
            inos.append(number(st.st_ino, 'inode', 1))
        if len(set(inos)) != 8 or sum(i & 1 for i in inos) != 4:
            raise ValueError('need distinct inodes split 4/4')
        return tuple(inos)

    def fill(held):
        nonlocal started, original
        if held != target or started:
            raise ValueError('unexpected fill')
        started = True
        initial = snapshot(0)
        for fd in fds:
            if number(pwrite(fd, payload(fd, SIZE), 0), 'write') != SIZE:
                raise ValueError('short write')
            if number(fsync(fd), 'sync') != 0:
                raise ValueError('sync failed')
        if snapshot(SIZE) != initial:
            raise ValueError('inode changed during fill')
        original = initial
        return 0

    def truncate(held):
        nonlocal original
        expected, original = original, None
        if held != target or expected is None or snapshot(SIZE) != expected:
            raise ValueError('missing or changed filled fixture')
        for fd in fds:
            if number(ftruncate(fd, 0), 'truncate') != 0:
                raise ValueError('truncate failed')
        return 0

    return fill, truncate


def checked_trial(target, handles, *, fstat, pwrite, fsync, ftruncate, run,
                  mount, identity, statvfs, monotonic_ns, offsets_ns, wait_until,
                  payload, read_placement, opening, filled_delay_ns=0):
    """Return observations only after confirming the held files were emptied.

    Failed operations raise. A completed series can be void for timing or
    placement. The caller must keep all descriptors exclusively held.
    """
    if __package__:
        from .space_trial import trial
    else:
        from space_trial import trial

    fds = tuple(handles)
    target = number(target, 'target')
    if target in fds:
        raise ValueError('target reused as file')

    def key(st):
        return number(st.st_dev, 'device'), number(st.st_ino, 'inode', 1)

    expected = (run, mount)
    if identity(target) != expected:
        raise ValueError('wrong mount')
    root = key(fstat(target))

    def observe(held):
        if held != target or key(fstat(held)) != root or identity(held) != expected:
            raise ValueError('target changed')
        return expected

    files = {}

    def bound_stat(fd):
        st = fstat(fd)
        current = key(st)
        if current[0] != root[0] or current == root or files.setdefault(fd, current) != current:
            raise ValueError('wrong device or changed file')
        return st

    sync_end = None

    def sync(fd):
        nonlocal sync_end
        rc = fsync(fd)
        if rc == 0 and fd == fds[-1]:
            sync_end = monotonic_ns()
        return rc

    truncates = []

    def timed_truncate(fd, size):
        rc = ftruncate(fd, size)
        end = monotonic_ns()
        truncates.append(dict(fd=fd, inode=files[fd][1], end_ns=end))
        return rc

    fill, cut = callbacks(target, fds, fstat=bound_stat, pwrite=pwrite,
                          fsync=sync, ftruncate=timed_truncate, payload=payload)
    for fd in fds:
        bound_stat(fd)
    result = trial(target, run=run, mount=mount, identity=observe, statvfs=statvfs,
                   monotonic_ns=monotonic_ns, fill=fill, truncate=cut,
                   offsets_ns=offsets_ns, wait_until=wait_until,
                   read_placement=read_placement, opening=opening,
                   truncate_end=lambda: truncates[-1]['end_ns'],
                   filled_delay_ns=filled_delay_ns, fill_end=lambda: sync_end)
    first = result['measurement']['first_return']
    for item in truncates:
        item['through_first_return_ns'] = first['end_ns'] - item['end_ns'] if first else None
    result['truncates'] = truncates
    # Keep verification outside the measured interval, even on a missed return.
    try:
        observe(target)
        for fd in fds:
            if number(bound_stat(fd).st_size, 'size') != 0:
                raise ValueError('nonzero final size')
        observe(target)
    except Exception as exc:
        exc.observation_rows = result['rows']
        exc.trial_evidence = dict(result, run=run, mount=mount,
                                  truncate_end_ns=result['measurement']['truncate_end_ns'],
                                  error=repr(exc))
        raise
    result['target_identity'] = root
    result['file_identities'] = files
    return result
