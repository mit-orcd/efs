#!/usr/bin/env python3
"""mkdir() in seed_cell.py's two arms (first server stopped; new empty first server), mounted through member 2.

Run from a built tree, as seed_cell.py. Prints errno and seconds per call, then whether the directory is there.
"""
from pathlib import Path

exec(Path(__file__).with_name('seed_cell.py').read_text().split('\nfor x in (False, True):')[0])


def mkdirs(new_seed):
    print('ARM', 'new seed at the old address' if new_seed else 'CONTROL: seed only stopped', flush=True)
    c, _ = form('s' if new_seed else 'n', False)
    try:
        empty(c, 1)
        if new_seed:
            # K498: an emptied first server exits; the operator re-running --init-cluster is what still reaches the loop.
            c._first.discard(1)
            c.start(1)
            c.wait_log(1, r'listening on ', timeout=60)
        time.sleep(10)
        m = mount(c, 2)
        for n in (1, 2, 3):
            t = time.monotonic()
            try:
                os.mkdir(m.path / f'd{n}')
                got = 'ok'
            except OSError as e:
                got = f'errno {e.errno}'
            if got != 'ok' or not os.path.isdir(m.path / f'd{n}'):
                bad.append(n)
            took = time.monotonic() - t
            print(f'  mkdir {n}: {got} ({took:.1f} s); directory afterwards: {os.path.isdir(m.path / f"d{n}")}', flush=True)
        m.close()
    finally:
        c.stop_all()


for x in (False, True):
    try:
        mkdirs(x)
    except BaseException as e:
        bad.append('unfinished')
        print('  did not finish:', type(e).__name__, str(e)[:200], flush=True)
print('K497 mkdir cell', 'FAIL' if bad else 'PASS')
sys.exit(bool(bad))
