#!/usr/bin/env python3
"""Stage the four matched-IOR run directories into OUT from Astra's drivers (read with git show, never checked out).
usage: stage.py OUT MMDD     The only edits to Astra's files are the method's own (no mixed trial, slot map)
plus ports, store directory, mount point and run names."""
import ast, subprocess, sys
from pathlib import Path

out, day = Path(sys.argv[1]), sys.argv[2]
ASTRA = 'astra/ior-write-path-20261231:review-20261217/out/astra2-full-efs-three-20261231/'
slots = {'fcstor007': 9, 'fcstor008': 6, 'fcstor005': 6}
hosts = ['fcstor007', 'fcstor008', 'fcstor005', 'fcstor003']
legs = ['128-rdma-alt857', '128-tcp-alt857-ib']
drv = out / 'drv'
drv.mkdir(parents=True)


def show(path):
    return subprocess.check_output(['git', 'show', ASTRA + path], text=True)


def edit(name, changes):
    p = drv / name
    s = p.read_text()
    for old, new, n in changes:
        assert s.count(old) == n, (name, old, s.count(old))
        s = s.replace(old, new)
    ast.parse(s, feature_version=(3, 9))
    p.write_text(s)


for name, src in [('config.py', 'ior-storage/config.py'), ('device.py', 'ior-slot09/device.py'),
                  ('server.py', 'ior-resume/server.py'), ('direct.py', 'ior-after-trim/direct.py')]:
    (drv / name).write_text(show(src))
(drv / 'configure.py').write_text(show('ior-slot09/configure.py'))
(drv / 'full_driver.py').write_text(show('ior-resume/full_driver.py'))
subprocess.run([sys.executable, '-B', str(drv / 'configure.py'), str(drv / 'full_driver.py'),
                str(drv / 'driver.py')], check=True)
edit('server.py', [('assert nn==9', 'assert nn==' + repr(slots) + '[host]', 1),
                   ('if nn==9:parent.mkdir(mode=0o700,exist_ok=True)', 'assert parent.is_dir()', 1),
                   ('astra2-f3-20261231', 'ior105-20270102', 2)])
edit('driver.py', [('Slot 09,', 'ior105 matched,', 1), ('and reps==3 and mixed==1', 'and reps==3 and mixed==0', 1),
                   ('p==dict.fromkeys(hosts,9)', 'p==' + repr(slots), 1),
                   ("Path('/tmp/efs/mounts/astra2-f3')", "Path('/tmp/efs/mounts/ior105')", 1)])
edit('config.py', [("ep=['10.1.223.61:26351','10.1.223.62:26352','10.1.223.59:26353']",
                    "ep=['10.1.223.61:26600','10.1.223.62:26601','10.1.223.59:26602']", 1),
                   ("['61:26351','62:26352','59:26353']", "['61:26600','62:26601','59:26602']", 1)])
edit('direct.py', [('astra2-f3-20261231', 'ior105-20270102', 1)])

for n, build in enumerate(['base', 'cand', 'base', 'cand'], 1):
    run = 'ior105-c%02d-%s' % (n, day)
    d = out / 'runs' / run
    d.mkdir(parents=True, mode=0o700)
    params = dict(builds={}, after=None, legs=legs, placements={t: slots for t in legs},
                  writers={t: {} for t in legs}, settings={}, reps=3, mixed=0, name=run,
                  build='ior105-%s-build' % build)
    (d / 'settings.py').write_text(''.join(k + '=' + repr(v) + '\n' for k, v in params.items()))
    for f in ['config.py', 'device.py', 'server.py', 'driver.py']:
        (d / f).write_bytes((drv / f).read_bytes())
    for h in hosts:
        (d / h).mkdir(mode=0o700)
        (d / (h + '.steps')).write_text('')
(out / 'runs' / 'ior105-direct.py').write_bytes((drv / 'direct.py').read_bytes())
