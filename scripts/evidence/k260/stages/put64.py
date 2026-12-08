#!/usr/bin/env python3
# put64.py TREE   measurement variant, not a product change: 64 client uploads at once instead of EFS_WRITE_PIPELINE (32),
# in the upload code and its parity reserve only (RDMA, reads and FUSE sizes keep 32).
import sys, pathlib
for path, after in (("src/client/write.c", "#include <sys/stat.h>\n"), ("src/client/bufpool.c", '#include "buf_memory_limit.h"\n')):
    p = pathlib.Path(sys.argv[1]) / path; s = p.read_text()
    assert s.count(after) == 1, (path, after)
    p.write_text(s.replace(after, after + "#undef EFS_WRITE_PIPELINE\n#define EFS_WRITE_PIPELINE 64\n"))
