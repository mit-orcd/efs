#!/usr/bin/env python3
"""K190: in a throwaway copy of a built tree, log every REPORT sent, applied or not, for k017_inside.py.

Usage, from the copy's root: python3 <this script>; then rebuild efs-fuse. With EFS_DCACHE_TRACE=1 the mount writes one
`report-round ino= size= rc= ci=` line per file of every send: the size claimed, the chunks whose records went, the
answer. The product's own `report` lines show only the round that succeeded.
"""
from pathlib import Path

p = Path('src/client/write.c')
s = p.read_text()
at = '            report_sent |= efs_client_rpc_last_sent();\n'
assert s.count(at) == 1
p.write_text(s.replace(at, at + '''            if (dcache_trace_on())
                for (uint32_t i = 0; i < in; i++) {
                    flockfile(stderr);
                    fprintf(stderr, "report-round ino=%llu size=%llu rc=%d ci=",
                            (unsigned long long)irecs[i].ino, (unsigned long long)irecs[i].size, rc);
                    for (uint32_t k = 0; k < cn; k++)
                        if (crecs[k].ino == irecs[i].ino)
                            fprintf(stderr, "%u,", crecs[k].chunk_index);
                    fputc('\\n', stderr);
                    funlockfile(stderr);
                }
'''))
print('report-round line added')
