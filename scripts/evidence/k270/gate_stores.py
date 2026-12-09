#!/usr/bin/env python3
"""Run a k33_daemons driver with its member stores on the data volume.

  STORE_ROOT=/data1/efs/runs/<run> TMPDIR=<mountable dir> python3 gate_stores.py DRIVER.py ARG...

Each member store <cluster>/nI becomes a symlink to a new directory under STORE_ROOT, so mount points and logs stay
under TMPDIR (amd's AppArmor refuses FUSE mounts under /data1). STORE_ROOT is left for the caller to remove."""
import os, runpy, sys, tempfile
from pathlib import Path

driver = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(driver.parents[3] / 'tests'))
import k33_daemons  # noqa: E402

root = os.environ['STORE_ROOT']
init = k33_daemons.Cluster.__init__


def linked(self, *args, **kwargs):
    init(self, *args, **kwargs)
    store = Path(tempfile.mkdtemp(prefix=self.dir.name + '-', dir=root))
    for i in self.ports:
        (store / f'n{i}').mkdir()
        (self.dir / f'n{i}').symlink_to(store / f'n{i}')
    print('stores', store, flush=True)


k33_daemons.Cluster.__init__ = linked
sys.argv = sys.argv[1:]
runpy.run_path(str(driver), run_name='__main__')
