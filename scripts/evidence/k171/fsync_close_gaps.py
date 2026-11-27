# Per file: seconds from the failed fsync to the failed close, in every kept mnt-f.log.
import glob, re, sys
from datetime import datetime
for log in sorted(glob.glob(sys.argv[1] + '/*b_geometry-full*-work/*/full/mnt-f.log')):
    fsync, out = {}, []
    for line in open(log, errors='replace'):
        m = re.match(r'(\S+)Z (?:efs-fuse (fsync|flush-meta)): quota exceeded .* ino=(\d+)', line)
        if not m:
            continue
        t = datetime.fromisoformat(m[1])
        if m[2] == 'fsync':
            fsync[m[3]] = t
        elif m[3] in fsync:
            out.append(round((t - fsync[m[3]]).total_seconds(), 2))
    print(log.split('/')[-4], out)
