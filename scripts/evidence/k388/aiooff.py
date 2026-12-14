#!/usr/bin/env python3
# K388 EXPERIMENT, scratch tree only, for trees from before the mount cleared FUSE_CAP_ASYNC_DIO (2cbca7476): the mount does not ask for FUSE_ASYNC_DIO (libfuse asks by default).
p = 'src/client/efs_fuse/plock_init.c'
t = open(p).read()
a = '            conn->want |= FUSE_CAP_ASYNC_DIO;'
assert t.count(a) == 1
open(p, 'w').write(t.replace(a, '            conn->want &= ~FUSE_CAP_ASYNC_DIO;'))
