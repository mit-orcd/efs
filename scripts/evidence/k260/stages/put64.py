#!/usr/bin/env python3
# put64.py TREE [UPLOADS [SENDBUFS]]   measurement variant, not a product change: UPLOADS (64) client uploads at once
# instead of EFS_WRITE_PIPELINE (32), in the upload code and its parity reserve only (reads and FUSE sizes keep 32);
# SENDBUFS also changes the RDMA send buffers per connection (EFS_RDMA_NSEND, else 32).
import sys, pathlib
tree = pathlib.Path(sys.argv[1]); n = int(sys.argv[2]) if len(sys.argv) > 2 else 64
def sub(path, old, new):
    p = tree / path; s = p.read_text()
    assert s.count(old) == 1, (path, old)
    p.write_text(s.replace(old, new))
for path, after in (("src/client/write.c", "#include <sys/stat.h>\n"), ("src/client/bufpool.c", '#include "buf_memory_limit.h"\n')):
    sub(path, after, after + "#undef EFS_WRITE_PIPELINE\n#define EFS_WRITE_PIPELINE %d\n" % n)
if len(sys.argv) > 3:
    sub("src/common/rdma.c", "#define EFS_RDMA_NSEND         EFS_WRITE_PIPELINE\n", "#define EFS_RDMA_NSEND         %d\n" % int(sys.argv[3]))
