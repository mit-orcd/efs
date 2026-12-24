"""Sum the fullest RPC-PROF line of every mount log (EFS_RPC_PROF=1) under DIR: metadata calls and waits of one run.
Needs the build pair_load.sh makes (a line on every call; a released client prints at most every 2 s). A few calls made at
the same instant as the last print can be missing. Usage: rpc_counts.py DIR."""
import re, sys
from pathlib import Path
total, mounts, lines = {}, 0, {'opid_admission': 0, 'retry_stop': 0}
for f in Path(sys.argv[1]).rglob('*.log'):
    text = f.read_text(errors='replace')
    lines['opid_admission'] += text.count('opid-admission:')
    lines['retry_stop'] += text.count('retry-stop')
    prof = [x for x in text.splitlines() if 'RPC-PROF calls=' in x]
    if prof:
        mounts += 1
        for k, v in re.findall(r' (\w+)=(\d+)', max(prof, key=lambda x: int(x.split('calls=', 1)[1].split()[0])).split('RPC-PROF', 1)[1]):
            total[k] = total.get(k, 0) + int(v)
print('mounts=%d %s %s' % (mounts, ' '.join('%s=%d' % x for x in total.items() if not x[0].endswith('_us')),
                           ' '.join('%s_lines=%d' % x for x in lines.items())))
