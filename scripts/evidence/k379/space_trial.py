"""Caller-driven K379C logical space trial. No mount or placement management."""
if __package__:
    from .space_sampler import SpaceSampler
    from .space_return import number, poll_plan
else:
    from space_sampler import SpaceSampler
    from space_return import number, poll_plan


def trial(target, *, run, mount, identity, statvfs, monotonic_ns, fill, truncate,
          offsets_ns, wait_until, read_placement, opening, truncate_end, filled_delay_ns=0, fill_end=None):
    """Use a held target. Checked operations return integer zero or raise.

    wait_until takes an absolute monotonic deadline. Overdue polls still
    execute in order. Offsets are relative to successful truncate completion.
    """
    delay = number(filled_delay_ns, "filled_delay_ns")
    plan = poll_plan(offsets_ns)

    last = 0

    def clock():
        nonlocal last
        now = number(monotonic_ns(), 'clock')
        if now < last:
            raise ValueError('clock regression')
        last = now
        return now

    def checked(operation, name):
        if identity(target) != (run, mount):
            raise ValueError('identity changed before ' + name)
        rc = operation(target)
        if type(rc) is not int or rc != 0:
            raise ValueError(name + ' failed')

    sampler = SpaceSampler(target, run=run, mount=mount, post_count=len(plan),
                           statvfs=statvfs, monotonic_ns=clock, identity=identity,
                           read_placement=read_placement, opening=opening)
    origin = None
    timing = dict(requested_ns=delay, sync_end_ns=None, actual_ns=None)
    try:
        sampler.sample('before')
        checked(fill, 'fill')
        # The fixture records final sync before its inode and size checks.
        synced = clock() if fill_end is None else number(fill_end(), 'sync end')
        if synced < last:
            raise ValueError('clock regression at sync')
        last = synced
        timing['sync_end_ns'] = synced
        deadline = synced + delay
        if delay and clock() < deadline:
            wait_until(deadline)
            if clock() < deadline:
                raise ValueError('early wake before filled observation')
        sampler.sample('filled')
        before, filled = sampler.rows
        timing['actual_ns'] = filled['start_ns'] - synced
        if filled['f_bavail'] * filled['f_frsize'] >= before['f_bavail'] * before['f_frsize']:
            raise ValueError('no observed drop')
        checked(truncate, 'truncate')
        origin = number(truncate_end(), 'last truncate end')
        if origin < last or origin > clock():
            raise ValueError('invalid truncate marker')
        sampler.mark_truncated(origin)
        for offset in plan:
            deadline = origin + offset
            if clock() < deadline:
                wait_until(deadline)
                if clock() < deadline:
                    raise ValueError('early wake')
            sampler.sample('post')
        return dict(rows=sampler.rows, offsets_ns=plan, filled_delay=timing,
                    measurement=sampler.result())
    except Exception as exc:
        rows = sampler.rows
        if len(rows) >= 2 and 'start_ns' in rows[1]:
            timing['actual_ns'] = rows[1]['start_ns'] - timing['sync_end_ns']
        exc.trial_evidence = dict(rows=rows, offsets_ns=plan, filled_delay=timing,
                                  error=repr(exc), run=run, mount=mount, truncate_end_ns=origin)
        raise
