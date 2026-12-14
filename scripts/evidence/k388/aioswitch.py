#!/usr/bin/env python3
# K388 EXPERIMENT, scratch tree only, for trees from before the mount cleared FUSE_CAP_ASYNC_DIO (2cbca7476): one binary, the capability chosen at mount time: K388_NOASYNC set, not asked.
p = 'src/client/efs_fuse/plock_init.c'
t = open(p).read()
a = '            conn->want |= FUSE_CAP_ASYNC_DIO;'
assert t.count(a) == 1
open(p, 'w').write(t.replace(a, '            conn->want = getenv("K388_NOASYNC") ? conn->want & ~FUSE_CAP_ASYNC_DIO\n'
                                '                                                : conn->want | FUSE_CAP_ASYNC_DIO;'))
