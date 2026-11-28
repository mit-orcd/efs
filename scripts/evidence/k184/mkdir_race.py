#!/usr/bin/env python3
"""K184 follow-up: can two mkdir of one name both succeed? POSIX wants one success and one EEXIST.

For trees before K189 (devel 0fc2c0748, the K184 branch): `patch` adds the two hold points to a COPY of the tree.
Later trees have them in the fault build and tests/test_k189_mkdir_exclusive.py holds them; only `load` and
`load-root` here still run on those, unpatched:
  mkdir_race.py patch TREE [layout-check]   add them; layout-check also gives mkdir_batch the apply check that
                                            create_file_batch has (K184), to see whether that check is enough
From a built copy (`make tests/faults/efsd efs-fuse efs-mgmt`), 3 members and 2 mounts:
  run.py mkdir_race.py plain    mount root (LOCAL), child inode in the other Raft group, which a nested directory never
                                picks (efs_kv_mkdir_shard): `a` is held after it found the name absent and before its
                                transaction; `b` makes the name and a file in it.
  run.py mkdir_race.py spread   child inode in the parent's group: `a` is held before its log entry, the directory
                                starts to split, `b` is held after it found the name absent; `a`, then `b`, run on.
  run.py mkdir_race.py load     no holds, product spread threshold: both mounts mkdir the same 600 names at once in a
                                nested directory; load-root: the same in the mount root.
Prints K184-MKDIR lines; the state afterwards is read on a third mount, on member 3, made after both calls returned.
Exit 0: no name had two winners; 3: some name had two; anything else: the run itself failed."""
import errno, os, sys, tempfile, threading, time
from pathlib import Path


def patch(tree, layout_check):
    def insert(name, before, text):
        p = Path(tree) / name
        s = p.read_text()
        assert s.count(before) == 1, (name, before)
        p.write_text(s.replace(before, text + before))

    hold = lambda env, cond='': f'#if EFS_FAULTS\n{cond}host_fault_hold_file("{env}");\n#endif\n'
    insert('src/server/raft_host.c', '            fill_txid(h,&t);\n            rc=host_mkdir_alloc_reserve(',
           hold('EFS_FAULT_MKDIR_HOLD_TXN_FILE'))
    insert('src/server/raft_host.c', '            rc = host_propose_wait(h, efs_raft_shard_group(psh), mkcmd, mklen,\n',
           hold('EFS_FAULT_MKDIR_HOLD_LOG_FILE', 'if(prow.layout==EFS_META_LAYOUT_LOCAL)'))
    if layout_check:
        insert('src/meta/meta_apply/create.c',
               '    rc = efs_meta_apply_lookup(kv, parent, name, &dent);\n    if (rc == EFS_OK)\n        return EFS_ERR_EXIST;\n',
               '    if (efs_kv_dentry_shard(parent, name, parent_row.layout) != dsh)\n        return EFS_ERR_STALE;\n')
    print('patched', tree, 'with the layout check' if layout_check else '')


def attempt(op):
    try:
        op()
        return 'ok'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


def number(path):  # the inode number behind a name, None when there is no such name
    try:
        return os.stat(path).st_ino
    except FileNotFoundError:
        return None


def held_case(case, c, a, b, gates):
    import k33_daemons as k
    from test_k154_foreign_retry import lane, wait
    logs = lambda: ''.join(c.log(i) for i in (1, 2, 3))
    rel = Path() if case == 'plain' else Path(case)
    d = a.path / rel
    d.mkdir(exist_ok=True)
    parent = os.stat(d).st_ino
    # the Raft group of an inode is the parity of its shard, so of its number: probe until the child lands where wanted
    for j in range(4096):
        target = f't{j}'
        if case == 'spread' and lane(target) % 2 != 1:
            continue
        (d / target).mkdir()
        child = os.stat(d / target).st_ino
        (d / target).rmdir()
        same = child % 2 == parent % 2
        if same == (case == 'spread') and child % 4096 != parent % 4096:  # shard = number & 0xFFF
            break
    else:
        raise AssertionError('no name with the wanted child group')
    seeds = [f'seed{j}' for j in range(4)] if case == 'spread' else []
    for s in seeds:
        (d / s).write_bytes(b'')
    results = {'a': [], 'b': []}
    make = lambda who, m: threading.Thread(
        target=lambda: results[who].append(attempt((m.path / rel / target).mkdir)), daemon=True)
    ta, tb = make('a', a), make('b', b)
    writers = {}

    def start_held(thread, kind):
        env = f'EFS_FAULT_MKDIR_HOLD_{kind.upper()}_FILE'
        os.mkfifo(gates[kind])
        thread.start()
        wait(c, f'{case}: mkdir held at {env}', lambda: f'host-fault: {env} held' in logs())
        writers[kind] = os.open(gates[kind], os.O_WRONLY)
        gates[kind].unlink()

    def release(kind):
        fd = writers.pop(kind)
        os.write(fd, b'1')
        os.close(fd)

    try:
        if case == 'plain':
            start_held(ta, 'txn')
            tb.start()
            tb.join(timeout=60)
            first, second, winner, kind = tb, ta, b, 'txn'
        else:
            start_held(ta, 'log')
            (b.path / rel / 'spread0').write_bytes(b'')  # fifth entry: SPLITTING
            start_held(tb, 'txn')
            release('log')
            ta.join(timeout=60)
            first, second, winner, kind = ta, tb, a, 'txn'
        assert not first.is_alive(), f'{case}: the first mkdir did not return'
        inside = winner.path / rel / target / 'inside'
        before = (attempt(lambda: inside.write_bytes(b'kept')), number(winner.path / rel / target))
        release(kind)
        second.join(timeout=60)
    finally:
        for k_ in list(writers):
            release(k_)
        for g in gates.values():
            g.unlink(missing_ok=True)
    assert not ta.is_alive() and not tb.is_alive(), f'{case}: a mkdir did not return'
    fresh = k.Mount(c, 3, 'fresh')  # nothing about the name is cached here
    viewer = fresh.path / rel
    listing = os.listdir(viewer)
    now = number(viewer / target)
    reachable = attempt(lambda: (viewer / target / 'inside').read_bytes())
    won = [w for w in results if results[w] == ['ok']]
    print(f'K184-MKDIR {case}: a={results["a"]} b={results["b"]}; first winner made inode {before[1]} and a file in it '
          f'({before[0]}); the name is now inode {now}, listed {listing.count(target)} time(s); that file now: '
          f'{reachable}; parent nlink {os.stat(viewer).st_nlink}, entries that are directories '
          f'{sum((viewer / n).is_dir() for n in set(listing))}', flush=True)
    if case == 'spread':
        refused = any('raft-host: apply create rc=-14 ' in x and x.endswith(f'name={target}') for x in logs().splitlines())
        print(f'K184-MKDIR spread: a log entry was refused as stale: {refused}', flush=True)
    fresh.close()
    return len(won) == 2


def load(case, c, a, b):
    rel = Path() if case == 'load-root' else Path(case)
    (a.path / rel).mkdir(exist_ok=True)
    names = [f'n{j}' for j in range(600)]
    results = [{}, {}]
    gate = threading.Barrier(2, timeout=60)
    end = time.monotonic() + 150

    def worker(i, m):
        try:
            for n in names:
                gate.wait()
                results[i][n] = attempt((m.path / rel / n).mkdir)
                gate.wait()
                if i == 0 and time.monotonic() > end:
                    gate.abort()
                    return
        except threading.BrokenBarrierError:
            pass  # the other thread stopped; the count of names offered by both shows how far the run got

    threads = [threading.Thread(target=worker, args=(i, m), daemon=True) for i, m in enumerate((a, b))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(170)
    assert not any(t.is_alive() for t in threads), 'a mkdir did not return'
    done = [n for n in names if n in results[0] and n in results[1]]
    twice = [n for n in done if results[0][n] == 'ok' == results[1][n]]
    other = sorted({r for i in (0, 1) for r in results[i].values()} - {'ok', 'EEXIST'})
    import k33_daemons as k
    fresh = k.Mount(c, 3, 'fresh')
    listing = os.listdir(fresh.path / rel)
    print(f'K184-MKDIR {case}: {len(done)} names offered by both mounts; both succeeded for {len(twice)}; other errors '
          f'{other}; listed {len(listing)} ({len(set(listing))} distinct); parent nlink '
          f'{os.stat(fresh.path / rel).st_nlink} for {len(set(listing))} subdirectories', flush=True)
    fresh.close()
    return bool(twice)


def main():
    case = sys.argv[1]
    sys.path.insert(0, os.getcwd() + '/tests')
    import k33_daemons as k
    work = Path(tempfile.mkdtemp(prefix='efs-k184-mkdir-', dir=os.environ.get('TMPDIR')))
    (work / 'hold-migration').touch()
    gates = {kind: work / f'{kind}.fifo' for kind in ('log', 'txn')}
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp')
    if not case.startswith('load'):
        env.update(EFS_FAULT_DIR_SPREAD_MIN='4', EFS_FAULT_DIR_SERVE_FILE=str(work / 'hold-migration'))
        env.update({f'EFS_FAULT_MKDIR_HOLD_{kind.upper()}_FILE': str(path) for kind, path in gates.items()})
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
        twice = load(case, c, a, b) if case.startswith('load') else held_case(case, c, a, b, gates)
        a.close()
        b.close()
        k.assert_replicas_identical(c)
        print('K184-MKDIR replicas identical', flush=True)
    finally:
        c.stop_all()
    return 3 if twice else 0


if __name__ == '__main__':
    if sys.argv[1] == 'patch':
        patch(sys.argv[2], 'layout-check' in sys.argv[3:])
    else:
        raise SystemExit(main())
