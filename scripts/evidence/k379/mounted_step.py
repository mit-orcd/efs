#!/usr/bin/env python3
"""K379 through the real request path: four members on loopback, group 0 led by node 1 and group 2 by node 4, so
each leader hosts only one metadata group and must ask the other's leader for its lane stamps.

Run from a built tree (`make tests/faults/efsd efs-fuse efs-mgmt`) with EFS_STORE_ROOT set. Writes eight 4 MiB
files (four in each metadata group), truncates each to 0, then waits for `gc-status` on each leader to show truncate histories pending and then none.
PASS: each leader is seen with pending > 0, both reach 0 in 30 s and neither leader counted an unswept skip. Before the fix it never reaches 0."""
import json
import os, re, shutil, sys, tempfile, time
import stat
from contextlib import ExitStack, contextmanager
from subprocess import TimeoutExpired
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402


def status(c, node):
    rc, text = k.mgmt(c.env, 'gc-status', c.ep(node))
    m = re.search(r'trunc_pending group0=(\d+) group2=(\d+)', text)
    assert rc == 0 and m, text
    u = re.search(r'trunc_unswept=(\d+)', text)
    return int(m[1]), int(m[2]), int(u[1]) if u else None, text


def main():
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    work = Path(tempfile.mkdtemp(prefix='efs-k379-mounted-', dir=os.environ.get('TMPDIR')))
    c = k.Cluster(work, 'c', (1, 2, 3, 4), env)
    try:
        c.start(1)
        for i in (2, 3, 4):
            c.start(i, join=1)
        for i in (1, 2, 3, 4):
            c.wait_log(i, r'raft-host: formed: 4 members')
        k.place_leaders(c, 1, groups=(0,), timeout=30)
        k.place_leaders(c, 4, groups=(2,), timeout=30)
        m = k.Mount(c, 2, 'writer')
        # A file's group is its inode's low bit (odd: group 0, even: group 2) and root's files are group 0, so half go
        # under a directory with an even inode.
        even = None
        for i in range(16):
            d = m.path / f'd{i}'
            d.mkdir()
            if d.stat().st_ino % 2 == 0:
                even = d
                break
        assert even is not None, 'no directory with an even inode in 16 tries'
        names = [m.path / f'f{i}' for i in range(4)] + [even / f'f{i}' for i in range(4)]
        for f in names:
            with open(f, 'wb') as out:
                out.write(k.payload(f.name, 4 << 20))
                out.flush()
                os.fsync(out.fileno())
        inos = [f.stat().st_ino for f in names]
        assert {n % 2 for n in inos} == {0, 1}, 'files cover one group only: %s' % inos
        for f in names:
            os.truncate(f, 0)
        # The count is filled by the sweep pass, so it reads 0 until a pass has seen the truncates: wait for each
        # leader to show its own group pending first (it stays up for one pass period, 1 s).
        at = time.monotonic()
        most = [0, 0]
        while True:
            a, b = status(c, 1), status(c, 4)
            most = [max(most[0], a[0]), max(most[1], b[1])]
            if all(most) and not a[0] and not b[1]:
                break
            assert time.monotonic() - at < 30, 'most pending %s, now:\n' % most + a[3] + b[3]
            time.sleep(.1)
        print('pending %s then 0 after %.1f s, trunc_unswept %s and %s' % (most, time.monotonic() - at, a[2], b[2]))
        assert not a[2] and not b[2], 'a leader skipped an inode: trunc_unswept %s %s' % (a[2], b[2])
        print('K379 mounted step: both one-group leaders retired the truncate histories PASS')
    finally:
        c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
    return 0


# Optional split-leader space observation. The original sweep above stays independent.
def instance(m, fd):
    """Match the pinned descriptor to the unique live EFS mount at the private path."""
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    ids = re.findall(r'^mnt_id:\s*([0-9]+)$', Path(f'/proc/self/fdinfo/{fd}').read_text(), re.M)
    rows = [line.split() for line in Path('/proc/self/mountinfo').read_text().splitlines()]
    matches = [r for r in rows if len(r) > 5 and
               re.sub(r'\\([0-7]{3})', lambda x: chr(int(x[1], 8)), r[4]) == str(m.path)]
    if not boot or len(matches) != 1 or ids != [matches[0][0]] or m.p.poll() is not None:
        raise ValueError('unverified mount instance')
    row = matches[0]
    if row[3] != '/' or row[row.index('-')+1] != 'fuse.efs-fuse':
        raise ValueError('wrong mount type or root')
    return boot + ':' + ids[0]


@contextmanager
def fixture(m, names, *, acquired=None):
    # Only two directory descriptors are held. Validate the entire lexical
    # mapping before opening either, without following or resolving paths.
    names = tuple(names)
    if (len(names) != 8 or any(not isinstance(p, Path) or not p.name or
                               '..' in p.parts or '\x00' in str(p) for p in names)
            or len(set(names)) != 8):
        raise ValueError('invalid fixture paths')
    child = names[4].parent
    if (child.parent != m.path or child == m.path or child in names or
            any(p.parent != m.path for p in names[:4]) or
            any(p.parent != child for p in names[4:])):
        raise ValueError('conflicting fixture paths')
    with ExitStack() as stack:
        def hold(path, flags, parent=None):
            fd = os.open(path, flags | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            stack.callback(os.close, fd)
            if acquired is not None:
                acquired(fd)
            return fd

        directory = os.O_DIRECTORY | os.O_RDONLY
        root = hold(m.path, directory)
        mount = instance(m, root)
        sub = hold(child.name, directory, root)
        handles = []
        for path in names:
            parent = root if path.parent == m.path else sub
            if instance(m, parent) != mount:
                raise ValueError('changed parent mount')
            fd = hold(path.name, os.O_CREAT | os.O_EXCL | os.O_RDWR, parent)
            if instance(m, fd) != mount:
                raise ValueError('changed fixture mount')
            handles.append(fd)
        yield root, handles, mount


def calibrate(m, names, run, offsets, delay, topology, opening, read_placement):
    from space_call import observe

    acquired = []
    result = None
    primary = None
    try:
        with fixture(m, names, acquired=acquired.append) as (root, handles, mount):
            sub = acquired[1]
            child = os.fstat(sub)
            paths = dict(zip(handles, names))
            context = dict(paths={fd: str(path) for fd, path in paths.items()},
                           topology=topology, opening=opening, mode='calibration',
                           member_sweep='external per-inode evidence required for all eight truncates')
            try:
                result = observe(root, handles, run=run, mount=mount,
                                 identity=lambda fd: (run, instance(m, fd)),
                                 payload=lambda fd, size: k.payload(paths[fd].name, size),
                                 read_placement=read_placement, opening=topology,
                                 offsets_ns=offsets, os_api=os, time_api=time, filled_delay_ns=delay)
            except Exception as exc:
                # Keep the sampler's partial rows and clock readings exactly as captured.
                evidence = dict(getattr(exc, 'trial_evidence', {}))
                evidence.update(context, status='FAILED', run=run, mount=mount,
                                failure=dict(phase='observe', errno=getattr(exc, 'errno', None),
                                             error=repr(exc)))
                exc.trial_evidence = evidence
                primary = exc
                raise
            result.update(context)
            # Sampling is over. Bind both directories and each leaf without
            # following a replaced parent or opening any replacement file.
            probes = [(m.path, None, root, result['target_identity']),
                      (names[4].parent, root, sub, (child.st_dev, child.st_ino))]
            probes.extend((path, root if i < 4 else sub, fd, result['file_identities'][fd])
                          for i, (path, fd) in enumerate(zip(names, handles)))
            for path, parent, fd, expected in probes:
                try:
                    if instance(m, fd) != mount:
                        raise ValueError('changed fixture mount')
                    held = os.fstat(fd)
                    named = os.stat(path if parent is None else path.name,
                                    dir_fd=parent, follow_symlinks=False)
                    for st in (held, named):
                        if (st.st_dev, st.st_ino) != expected:
                            raise ValueError('changed calibration identity')
                        if fd in (root, sub):
                            if not stat.S_ISDIR(st.st_mode):
                                raise ValueError('expected directory')
                        elif not stat.S_ISREG(st.st_mode) or st.st_size != 0:
                            raise ValueError('expected empty regular file')
                except Exception as exc:
                    exc.observation_rows = result['rows']
                    exc.trial_evidence = dict(result, status='FAILED', failure=dict(
                        phase='final', fd=fd, path=str(path), errno=getattr(exc, 'errno', None),
                        error=repr(exc)))
                    primary = exc
                    raise
            result['observation'] = result['measurement']['observation']
    except OSError as exc:
        if exc is primary:
            raise
        diagnostic = dict(phase='fixture', operation='close', errno=exc.errno, error=repr(exc))
        if primary is not None:
            primary.trial_evidence['close_failure'] = diagnostic
            raise primary from None
        if result is not None:
            exc.trial_evidence = dict(result, status='FAILED', failure=diagnostic)
        raise
    return result


def check_mount_layout(work, path):
    """Validate the actual k33 writer destination before the first start."""
    store = Path(k.store_root())  # checked, canonical backing directory
    runs = Path('/data1/efs/runs')
    slots = Path('/tmp/efs/mounts')

    def refuse(reason):
        raise RuntimeError(f'unsafe K379 mount {path} for store {store}: {reason}')

    if store.is_relative_to(runs) and store != runs:
        expected = Path('/data1/efs/mounts') / store.relative_to(runs).parts[0]
    elif re.match(r'^/data1/[0-9]{2}(/|$)', str(store)):
        slot = Path(*store.parts[:3])
        assigned = Path(os.environ.get('EFS_MOUNT_ROOT') or '.')
        if assigned != slots and assigned.parent != slots:
            refuse(f'invalid D117 mount root {assigned}')
        # A bare numbered slot has no run ID. Preserve any known run
        # from the store, work directory or explicit D117 assignment.
        known = {p.relative_to(slot).parts[0] for p in (store, work.parent)
                 if p != slot and p.is_relative_to(slot)}
        if assigned != slots:
            known.add(assigned.name)
        # With TMPDIR already inside the mount tree, mount_path leaves
        # work unchanged. Its first component under slots names the run.
        if work != slots and work.is_relative_to(slots):
            known.add(work.relative_to(slots).parts[0])
        if not known and work.parent == slot:
            known.add(work.name)
        if len(known) != 1 or '..' in known:
            refuse('missing or conflicting numbered run')
        expected = slots / known.pop()
    else:
        refuse('unknown store layout')
    if '..' in path.parts or not path.is_relative_to(expected):
        refuse(f'expected under {expected}')
    # The final directories need not exist yet. Check existing ancestors
    # separately so a later link back inside cannot hide an escape.
    for part in (*reversed(path.parents), path):
        resolved = Path(os.path.realpath(part))
        if resolved != part:
            refuse(f'{part} resolves to {resolved}')


def proposed_writer_path(work, current, *, run):
    """Compute the calibration writer destination. Caller supplies the assigned run ID.

    Never infer a booking from a scratch basename or a bare numbered store.
    Neither the cluster nor its work directory is changed here.
    """
    if type(run) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', run):
        raise RuntimeError(f'invalid K379 run {run!r}')
    store = Path(k.store_root())
    ordinary = Path('/data1/efs/mounts')
    numbered = Path('/tmp/efs/mounts')
    if store == Path('/data1/efs/runs') / run:
        assigned = ordinary / run
    elif re.fullmatch(r'/data1/[0-9]{2}', str(store)):
        assigned = numbered / run
    else:
        raise RuntimeError(f'unmatched K379 store {store} for {run}')
    if (os.environ.get('EFS_STORE_ROOT') != str(store) or
            os.environ.get('EFS_MOUNT_ROOT') != str(assigned)):
        raise RuntimeError(f'expected explicit K379 store {store} and mount {assigned}')

    for path in (store, work, current):
        if not path.is_absolute() or '..' in path.parts:
            raise RuntimeError(f'invalid K379 path {path}')
        for part in (*reversed(path.parents), path):
            if Path(os.path.realpath(part)) != part:
                raise RuntimeError(f'noncanonical K379 component {part}')

    suffix = Path('.m/c/writer')
    if (not re.fullmatch(r'efs-k379-mounted-[A-Za-z0-9_-]+', work.name) or
            current != k.mount_path(work) / suffix or
            (re.match(r'^/data1/[0-9]{2}/', str(work)) and not work.is_relative_to(store))):
        raise RuntimeError(f'unexpected K379 writer destination {current}')
    if current.is_relative_to(assigned):
        proposed = current
    else:
        # Only an untranslated work path may move in this proposal. Never
        # repair an existing assignment for another run or another layout.
        if (current != work / suffix or
                any(work.is_relative_to(root) for root in (ordinary, numbered, Path('/data1/efs/runs')))
                or re.match(r'^/data1/[0-9]{2}(/|$)', str(work))):
            raise RuntimeError(f'conflicting K379 destination {current}')
        proposed = assigned / work.name / suffix
    check_mount_layout(work, proposed)
    return proposed


def check_writer_destination(work, original, effective, run):
    """Repeat the assignment and no-link checks immediately before use."""
    expected = proposed_writer_path(work, original, run=run)
    if effective != expected:
        raise RuntimeError(f'changed K379 writer destination {effective}, expected {expected}')
    # realpath alone can silently leave inaccessible ancestors unresolved.
    # Only a missing suffix is safe for Mount's mkdir. Never adopt another
    # fixture's workspace, even if its writer directory is currently absent.
    private = effective.parents[2]
    for part in (*reversed(effective.parents), effective):
        try:
            mode = os.lstat(part).st_mode
        except FileNotFoundError:
            break
        except OSError as exc:
            raise RuntimeError(f'cannot verify K379 mount component {part}: {exc}') from exc
        if not stat.S_ISDIR(mode):
            raise RuntimeError(f'unsafe K379 mount component {part}')
        if part.is_relative_to(private) and part != work:
            raise RuntimeError(f'occupied K379 mount destination {part}')


def calibration_main(argv):
    """Calibration only. Return 0 for first return, 3 for no return, 2 for void."""
    from space_return import EXIT
    try:
        record = collect(argv)
    except (Exception, SystemExit) as exc:
        record = dict(getattr(exc, 'trial_evidence', {}))
        record.update(observation='void', error=repr(exc))
        record.setdefault('failure', dict(phase='calibration', error=str(exc)))
    code = EXIT[record['observation']]
    record['exit_code'] = code
    print(json.dumps(record), file=sys.stderr if code == EXIT['void'] else sys.stdout, flush=True)
    return code


def collect(argv):
    from space_return import poll_plan
    usage = ('usage: mounted_step.py [--members 4|6 --calibrate RUN --offsets-ns N[,N...] '
             '[--filled-delay-ns N] [--mount-run RUN]]')
    if (len(argv) < 6 or argv[0] != '--members' or argv[1] not in ('4', '6')
            or argv[2] != '--calibrate' or not argv[3].strip() or argv[3].startswith('-')
            or argv[4] != '--offsets-ns' or not re.fullmatch(r'[0-9]+(,[0-9]+)*', argv[5])):
        raise SystemExit(usage)
    count, run = int(argv[1]), argv[3]
    offsets = poll_plan(map(int, argv[5].split(',')))
    tail = argv[6:]
    delay = 0
    if len(tail) >= 2 and tail[0] == '--filled-delay-ns' and re.fullmatch('[0-9]+', tail[1]):
        delay = int(tail[1])
        tail = tail[2:]
    mount_run = None
    if tail:
        if (tuple(tail) != ('--mount-run', run)
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', run)):
            raise SystemExit(usage)
        mount_run = run

    from leader_view import parse
    positions = tuple(range(1, count + 1))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    work = Path(tempfile.mkdtemp(prefix='efs-k379-mounted-', dir=os.environ.get('TMPDIR')))
    c = k.Cluster(work, 'c', positions, env)
    try:
        if mount_run is None:
            check_mount_layout(work, c.mnt / 'writer')
        else:
            original = c.mnt / 'writer'
            c.mnt = proposed_writer_path(work, original, run=mount_run).parent
            check_writer_destination(work, original, c.mnt / 'writer', mount_run)
        c.start(1)
        for i in positions[1:]:
            c.start(i, join=1)
        for i in positions:
            c.wait_log(i, f'raft-host: formed: {count} members')
        # With four or six members the default voter sets are {1,2,3} and {2,3,4}.
        # place_leaders and ep take logical positions, but placement reports actual IDs.
        assigned = {i: c.node_id(i) for i in positions}
        if set(assigned.values()) != set(positions):
            raise AssertionError(f'invalid assigned IDs: {assigned}')
        # status reports (serves, mask). ID 1 may have an old group-2 mask
        # after retirement, but voters_ok still requires it not to serve.
        def ready(i, view):
            if 0 not in view or 2 not in view or not k.voters_ok(assigned[i], view, count):
                return False
            # Formation is already logged. A retired replica can have an
            # older mask, but not the unformed zero or out-of-range bits.
            if assigned[i] == 1:
                mask = view[2][1]
                return type(mask) is int and 0 < mask < (1 << 16)
            return True

        observed = c.wait_voters(positions, ready)
        if observed.keys() != assigned.keys() or not all(ready(i, observed[i]) for i in assigned):
            raise AssertionError(f'incomplete voters: {observed}')
        by_id = {node: i for i, node in assigned.items()}
        g0, g2 = by_id[1], by_id[4]
        k.place_leaders(c, g0, groups=(0,), timeout=30)
        # Group 0 can move during the second transfer. Check both in that final snapshot.
        placement = k.place_leaders(c, g2, groups=(2,), timeout=30)
        if placement.get(0) != 1 or placement.get(2) != 4:
            raise AssertionError(f'final placement {placement}, expected group 0 on ID 1 and group 2 on ID 4')
        # Transfers return a map, not evidence of every reporter. Ask the
        # intended mount endpoint for a fresh, complete placement section.
        seed = c.ep(2)
        rc, text = k.mgmt(c.env, 'status', seed)
        try:
            view = parse(rc, text, members=count)
        except ValueError as exc:
            raise AssertionError(f'independent placement rc={rc}: {exc}') from exc
        if view['leaders'] != placement or set(view['reporters']) != set(assigned.values()):
            raise AssertionError(f'independent placement disagrees with transfers: {view}')
        if mount_run is not None:
            check_writer_destination(work, original, c.mnt / 'writer', mount_run)
        m = k.Mount(c, 2, 'writer')
        # A file's group is its inode's low bit (odd: group 0, even: group 2) and root's files are group 0, so half go
        # under a directory with an even inode.
        even = None
        for i in range(16):
            d = m.path / f'd{i}'
            d.mkdir()
            if d.stat().st_ino % 2 == 0:
                even = d
                break
        if even is None:
            raise AssertionError('no directory with an even inode in 16 tries')
        names = [m.path / f'f{i}' for i in range(4)] + [even / f'f{i}' for i in range(4)]
        opening = dict(rc=rc, text=text)
        topology = dict(members=count, assigned=assigned, leaders=view['leaders'],
                        terms=view['terms'], reporters=view['reporters'],
                        voters=observed, mount_position=2)

        def read_placement():
            rc, text = k.mgmt(c.env, 'status', seed)
            return dict(parse(rc, text, members=count), text=text)

        record = calibrate(m, names, run, offsets, delay, topology, opening, read_placement)
        # Check once more after the final poll. Even matching observations
        # cannot exclude movement between successive placement queries.
        receipt = {}
        try:
            rc, text = k.mgmt(c.env, 'status', seed)
            receipt.update(rc=rc, text=text)
            closing = parse(rc, text, members=count)
            if (set(closing['reporters']) != set(view['reporters']) or
                    closing['leaders'] != view['leaders'] or closing['terms'] != view['terms']):
                raise ValueError(f'differs from {view}')
        except Exception as exc:
            if receipt:
                detail = f'rc={receipt["rc"]} {exc}: {receipt["text"]}'
            else:
                # A raised call has no return code. Even in text mode
                # TimeoutExpired may carry arbitrary bytes from either pipe.
                receipt['error'] = repr(exc)
                if isinstance(exc, TimeoutExpired):
                    receipt['timeout'] = exc.timeout
                    for key in ('stdout', 'stderr'):
                        data = getattr(exc, key)
                        receipt[key] = {'hex': data.hex()} if isinstance(data, bytes) else data
                detail = json.dumps(receipt)
            record.update(status='FAILED', opening=opening, closing=receipt,
                          failure=dict(phase='closing placement', error=repr(exc)))
            error = AssertionError(f'closing placement {detail}')
            error.trial_evidence = record
            raise error from exc
    finally:
        c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
    record.update(opening=opening, closing=receipt)
    return record


if __name__ == '__main__':
    if len(sys.argv) > 1:
        sys.exit(calibration_main(sys.argv[1:]))
    sys.exit(main())
