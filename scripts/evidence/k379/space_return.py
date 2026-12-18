"""Describe one mount's observed statvfs returns. No I/O or gate verdict."""


GC_PERIOD_NS = 1_000_000_000
EXIT = {'first_return': 0, 'no_return': 3, 'void': 2}


def poll_plan(offsets_ns):
    """Offsets from the last truncate. Zero is a valid first offset."""
    plan = tuple(number(t, 'offset') for t in offsets_ns)
    if not plan or any(b <= a for a, b in zip(plan, plan[1:])):
        raise ValueError('need strictly increasing poll offsets')
    if any(b - a > GC_PERIOD_NS for a, b in zip((0,) + plan, plan)):
        raise ValueError('first offset and every gap must be at most one GC period (1 s)')
    return plan


def number(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f'invalid or missing {name}')
    return value


def available_bytes(row):
    """EFS reports whole blocks derived from uint64 available bytes."""
    blocks = number(row.get('f_bavail'), 'f_bavail')
    unit = number(row.get('f_frsize'), 'f_frsize', 1)
    if blocks > (2**64 - 1) // unit:
        raise ValueError('available bytes exceed uint64')
    return blocks * unit


def placement(view):
    """Compare actual leader IDs and terms for both metadata groups."""
    if not isinstance(view, dict):
        raise ValueError('missing placement')
    for key in ('leaders', 'terms'):
        if not isinstance(view.get(key), dict) or set(view[key]) != {0, 2}:
            raise ValueError('incomplete placement')
    return tuple((number(view['leaders'][g], 'leader', 1), number(view['terms'][g], 'term', 1))
                 for g in (0, 2))


def measure(samples, *, run, mount, truncate_end_ns, post_count, opening):
    """Use externally supplied identity, monotonic origin and expected poll count."""
    if not all(isinstance(s, str) and s.strip() for s in (run, mount)):
        raise ValueError('missing run or mount')
    origin = number(truncate_end_ns, 'truncate_end_ns')
    count = number(post_count, 'post_count', 1)
    if not isinstance(samples, list) or len(samples) != count + 2:
        raise ValueError('need before, filled and every post-truncate poll')

    initial = placement(opening)
    void_reasons = []
    previous_poll = origin
    gaps = []
    observations = []
    previous_end = 0
    for index, row in enumerate(samples):
        phase = 'before' if index == 0 else 'filled' if index == 1 else 'post'
        if not isinstance(row, dict) or row.get('run') != run or row.get('mount') != mount:
            raise ValueError(f'sample {index}: identity mismatch')
        if (row.get('phase') != phase or number(row.get('seq'), 'seq') != index
                or number(row.get('rc'), 'rc') != 0):
            raise ValueError(f'sample {index}: wrong phase, sequence or unsuccessful call')
        start = number(row.get('start_ns'), 'start_ns')
        end = number(row.get('end_ns'), 'end_ns')
        if (start < previous_end or end < start or
                (index < 2 and end > origin) or (index >= 2 and start < origin)):
            raise ValueError(f'sample {index}: invalid time order')
        previous_end = end
        available = available_bytes(row)
        if placement(row.get('placement')) != initial:
            void_reasons.append(f'sample {index}: leader or term changed')
        observation = dict(seq=index, start_ns=start, end_ns=end, available_bytes=available)
        if phase == 'post':
            gap = end - previous_poll
            observation['sampling_gap_ns'] = gap
            gaps.append(gap)
            if gap > GC_PERIOD_NS:
                void_reasons.append(f'sample {index}: sampling gap {gap} ns exceeds 1 s')
            previous_poll = end
        observations.append(observation)

    before, filled, *post = observations
    baseline = before['available_bytes']
    if filled['available_bytes'] >= baseline:
        raise ValueError('no observed drop')
    # Retain the first crossing and any later fall below baseline. A crossing
    # says nothing about sustained return or the pending calibration rule.
    below = first = reversal = None
    for observation in post:
        if first is None:
            if observation['available_bytes'] >= baseline:
                first = observation
            else:
                below = observation
        elif reversal is None and observation['available_bytes'] < baseline:
            reversal = observation

    # Do not use a pre-truncate call as a post-truncate lower observation.
    previous = below['end_ns'] if below else origin
    outcome = 'void' if void_reasons else ('first_return' if first else 'no_return')
    return dict(run=run, mount=mount, truncate_end_ns=origin, before=before, filled=filled,
                observation=outcome, void_reasons=void_reasons, first_below_after_return=reversal,
                sampling_gaps_ns=gaps, max_sampling_gap_ns=max(gaps),
                clock_origin='monotonic_ns immediately after eighth successful ftruncate',
                elapsed_scope='Through first returning statvfs completion. Earlier files have longer '
                              'elapsed intervals. This is no upper bound for those files.',
                last_below=below, first_return=first, last_sample=post[-1],
                elapsed_upper_ns=first['end_ns'] - origin if first else None,
                sampling_gap_ns=first['end_ns'] - previous if first else None,
                unsampled_ns=first['start_ns'] - previous if first else None)
