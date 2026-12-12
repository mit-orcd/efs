#!/usr/bin/env python3
"""K329: count, p50, p99 and max of the durations syncms.so wrote, over the files given."""
import sys
v = sorted(float(x) for f in sys.argv[1:] for x in open(f).read().split())
print('fdatasync n=%d p50=%.1f p99=%.1f max=%.1f ms' % (len(v), v[len(v) // 2], v[len(v) * 99 // 100], v[-1]) if v else 'fdatasync n=0')
