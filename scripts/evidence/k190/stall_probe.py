#!/usr/bin/env python3
"""K190 truncate series, the 3.15 s fsync() of the forced runs: two evidence-only edits to an unpacked tree.

stall_probe.py TREE    edits TREE/src/client/inode_rpc.c and, on a tree without it, TREE/src/server/raft_host.c

Client (any build): "evidence: writer-view busy to the last attempt" when efs_client_rpc_writer_view gives up on
BUSY answers. Server (EFS_FAULTS only, devel): the report pause of truncate_series.py --forced. Devel has no cut, so
the trigger differs from this branch: here a REPORT pauses when its pack lost any record (had_stale); this branch
pauses one that cut. A devel run without the stall therefore does not show that the branch causes it.
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])


def put(path, anchor, text, before=False):
    s = path.read_text()
    assert s.count(anchor) == 1, (path.name, anchor)
    path.write_text(s.replace(anchor, text + anchor if before else anchor + text))


put(tree / 'src/client/inode_rpc.c', """        if (reply.status == EFS_INODE_RPC_BUSY) {
            if (attempt == 7 || rpc_writer_retry_pause(attempt) != EFS_OK)
""", """        if (reply.status == EFS_INODE_RPC_BUSY && attempt == 7)
            fprintf(stderr, "evidence: writer-view busy to the last attempt ino=%llu ci=%u\\n",
                    (unsigned long long)ino, ci);
""", before=True)

host = tree / 'src/server/raft_host.c'
if 'EFS_FAULT_REPORT_PAUSE_FILE' in host.read_text():
    print('stall probe added to', tree, '(the tree has its own pause hook)')
    raise SystemExit(0)
put(host, '/* K13: every REPORT record names an admitted ticket.', """#if EFS_FAULTS
static int host_fault_report_paused(efs_ino_t ino)
{
    const char *gate=getenv("EFS_FAULT_REPORT_PAUSE_FILE");
    unsigned long long named=0;
    /* sync: test-only fault or debug hook */
    FILE *f=gate?fopen(gate,"r"):NULL;
    if(!f)return 0;
    int n=fscanf(f,"%llu",&named);
    fclose(f);
    return n==1 && named==(unsigned long long)ino;
}

#endif

""", before=True)
put(host, '        t_fin0 = now_us_();\n', """#if EFS_FAULTS
        if (had_stale && host_fault_report_paused(recs[0].ino)) {
            (void)host_report_release(h, held);
            held = 0;
            fprintf(stderr,"host-fault: report paused ino=%llu\\n",(unsigned long long)recs[0].ino);
            for(int k=0;k<6000 && host_fault_report_paused(recs[0].ino);k++)usleep(10000);
        }
#endif
""", before=True)
print('stall probe added to', tree, '(pause hook ported)')
