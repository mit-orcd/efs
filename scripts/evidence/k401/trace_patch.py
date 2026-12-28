#!/usr/bin/env python3
"""K401 trace build only, never committed to src: makes ll_read() log each FUSE READ as it starts, with the number
of READs the daemon is serving at that moment. Usage: trace_patch.py TREE"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/client/efs_fuse/ll_run.c'
s = p.read_text()
head = 'void ll_read(fuse_req_t req, fuse_ino_t ino, size_t size, off_t off,\n             struct fuse_file_info *fi)\n{\n'
assert s.count(head) == 1
a = s.index(head) + len(head)
b = s.index('efs_delegation_leave(&use);', a) + len('efs_delegation_leave(&use);')
s = s[:a] + '''    static int inflight;
    int now = __atomic_add_fetch(&inflight, 1, __ATOMIC_RELAXED);
    fprintf(stderr, "K401R off=%lld size=%zu inflight=%d fh=%llx tid=%d\\n", (long long)off, size, now,
            (unsigned long long)fi->fh, (int)gettid());
''' + s[a:b] + '\n    __atomic_sub_fetch(&inflight, 1, __ATOMIC_RELAXED);' + s[b:]
p.write_text(s)
