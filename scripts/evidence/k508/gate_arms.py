#!/usr/bin/env python3
"""K508 gate run on efs4: the stop arm, head and devel control in turns of 5 tries, each until the state is shown in 8
tries or 60 are spent. Pass: head shown 8 or more with 0 wrong among all its tries; control shown 8 or more with at
least half of those wrong.

usage: gate_arms.py PREFIX   (built trees /data1/efs/src/<commit>-k508plain; stops before /data1 loses its free fifth)"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

src = Path('/data1/efs/src')
cell = Path(__file__).resolve().parent / 'plain_full_disk.py'
arms = [('ctl', '4f40b7c16f9f'), ('head', 'ecda824293')]
delays = ['0.3', '0.3', '1', '2', '2']
total = {k: [0, 0, 0, 0] for k, _ in arms}  # shown, tries, wrong, wrong among shown
total['head'] = [2, 5, 0, 0]  # k508n-head0, the same rule; the run was cut short for space

for turn in range(12):
    for name, commit in arms:
        t = total[name]
        if t[0] >= 8 or t[1] >= 60:
            continue
        disk = shutil.disk_usage('/data1')
        if disk.free - (100 << 20) < disk.total // 5:
            sys.exit(f'stopped: /data1 free {disk.free}')
        run = f'{sys.argv[1]}-{name}{turn}'
        env = dict(os.environ, K508_ROOM='stop', K508_AFTER='0', LD_LIBRARY_PATH='/data1/efs/libfuse/3.18.3/lib')
        with open(src / f'{run}.out', 'w') as out:
            rc = subprocess.run(['python3', str(cell), str(src / f'{commit}-k508plain'), run, '192.168.2.17', *delays],
                                env=env, stdout=out, stderr=subprocess.STDOUT).returncode
        log = (src / f'{run}.out').read_text(errors='replace')
        count = re.search(r'^K508 plain: .* reached=(\d+)', log, re.M)
        if not count:
            sys.exit(f'{run} rc={rc} no count line')
        shown, wrong = int(count[1]), len(re.findall(r'^WRONG', log, re.M))
        both = len(re.findall(r'^try=.* state=True .*\nWRONG', log, re.M))
        t[0] += shown
        t[1] += len(delays)
        t[2] += wrong
        t[3] += both
        print(f'{run} {commit} rc={rc} shown={shown} wrong={wrong} total: shown={t[0]} tries={t[1]} wrong={t[2]} '
              f'wrong_shown={t[3]}', flush=True)

for name, (shown, tries, wrong, both) in total.items():
    print(f'ARM {name} shown={shown} tries={tries} wrong={wrong} wrong_shown={both}')
head, ctl = total['head'], total['ctl']
print('PASS' if head[0] >= 8 and not head[2] and ctl[0] >= 8 and 2 * ctl[3] >= ctl[0] else 'NOTRUN or FAIL')
print('done')
