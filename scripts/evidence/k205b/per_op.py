#!/usr/bin/env python3
"""python3 per_op.py <ops.jsonl>: per call name of tests/test_k106_halt_fsync_live.py's record ([thread, call, start,
seconds, errno]) the calls made, the calls that failed by errno, and the longest duration. `create` is
open(O_CREAT|O_EXCL)."""
import collections, errno, json, sys

ops = [json.loads(x) for x in open(sys.argv[1]) if x.strip()]
by = collections.defaultdict(list)
for o in ops:
    by[o[1]].append(o)
for name, v in sorted(by.items(), key=lambda kv: -max(o[3] for o in kv[1])):
    failed = collections.Counter(errno.errorcode.get(o[4], o[4]) for o in v if o[4])
    slow = sum(o[3] >= 5 for o in v)
    print(f'    {name:8s} calls={len(v):6d} failed={dict(failed) or 0} longest={max(o[3] for o in v):.2f}s 5s-or-more={slow}')
