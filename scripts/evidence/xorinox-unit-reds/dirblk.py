"""When does a nine-entry directory need a block? usage: dirblk.py <directory on the XFS under test>"""
import collections, os, sys, tempfile
seen = collections.Counter()
for i in range(400):
    with tempfile.TemporaryDirectory(dir=sys.argv[1]) as t:
        r = os.path.join(t, 'store'); os.mkdir(r)
        for n in ['kept'] + ['retired-%d' % i for i in range(8)]:
            with open(os.path.join(r, n), 'wb') as f: f.write(b'x' * 4096)
        full = os.stat(r)
        for i in range(8): os.unlink(os.path.join(r, 'retired-%d' % i))
        after = os.stat(r)
        big = (full.st_ino >= 2**32, os.stat(t).st_ino >= 2**32, os.stat(os.path.join(r, 'kept')).st_ino >= 2**32)
        seen[(full.st_ino >> 29, big, full.st_blocks * 512, after.st_blocks * 512, full.st_size)] += 1  # >> 29: the AG number on xorinox
print('(dir AG, 64-bit ino (dir, its parent, child), dir bytes with 9 entries, with 1, st_size with 9): runs')
for k, v in sorted(seen.items()): print(k, v)
