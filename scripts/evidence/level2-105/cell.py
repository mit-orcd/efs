"""Shared start and end of the level2-105 cells. Usage of a cell: CELL.py TREE RUNDIR [options]
TREE is the built tree (the harness is imported from TREE/tests); stores go to EFS_STORE_ROOT (else RUNDIR/stores),
logs to TMPDIR (else RUNDIR/tmp). Exit 0 PASS, 1 FAIL, 2 NOTRUN. At the hard limit the cell prints FAIL and ends; the
harness's janitor child then kills its processes by pidfd and unmounts its mounts."""
import os
import sys
import threading
from pathlib import Path


def setup(name, tree, rundir, limit):
    tree, rundir = Path(tree).resolve(), Path(rundir).resolve()
    for var, sub in (('EFS_STORE_ROOT', 'stores'), ('TMPDIR', 'tmp')):
        os.environ.setdefault(var, str(rundir / sub))
        os.makedirs(os.environ[var], exist_ok=True)
    os.chdir(tree)
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(tree / 'tests'), str(tree / 'tests/live')]

    def expired():
        print('%s: FAIL: hard limit of %d s reached' % (name, limit), flush=True)
        os._exit(1)
    t = threading.Timer(limit, expired)
    t.daemon = True
    t.start()
    return tree, rundir


def end(name, verdict, reason=''):
    print('%s: %s%s' % (name, verdict, ': ' + reason if reason else ''), flush=True)
    sys.stdout.flush()
    os._exit({'PASS': 0, 'FAIL': 1, 'NOTRUN': 2}[verdict])   # a thread stuck on a mount must not hold the verdict
