#!/usr/bin/env python3
"""D173 four-link observation hooks for an unpacked test build only."""
from pathlib import Path
import sys


if (Path.cwd() / ".git").exists() or not Path("src/raft/raft_log.c").is_file():
    sys.exit("Use a fresh git archive outside a checkout")

edits = {}


def edit(name, old, new):
    path = Path(name)
    text = edits.get(path, path.read_text())
    if text.count(old) != 1:
        sys.exit(f"{path} expected one occurrence of {old[:60]!r}")
    edits[path] = text.replace(old, new)


# Let an RDMA-capable server take RDMA clients but dial peer traffic over
# TCP in one comparison. The standard binary has no such environment knob.
p = "src/server/peer_pool.c"
edit(p, '#include <stdio.h>','#include <stdio.h>\n#include <stdlib.h>')
edit(p, 'if (efs_rdma_available() && (urc = efs_rdma_client_upgrade(nc)) != 0) {','''const char *peer_tcp=getenv("EFS_MEASURE_PEER_TCP");
    if (!(peer_tcp && !strcmp(peer_tcp,"1")) &&
        efs_rdma_available() && (urc = efs_rdma_client_upgrade(nc)) != 0) {''')
edit(p, '    peer_dial_end(&d, ar);\n    return nc;',r'''    peer_dial_end(&d, ar);
    fprintf(stderr,"matrix peer %s:%u channel=%s qp=%u\n",host,(unsigned)port,
            nc->rc ? "rdma" : "tcp",nc->rc ? efs_rdma_qpn(nc->rc) : 0u);
    return nc;''')
edit("include/efs/batch_obs.h","BO_INBOX_READ_CONSUMED, BO_COUNTER_N","BO_INBOX_READ_CONSUMED, BO_RAFT_TCP, BO_RAFT_RDMA, BO_COUNTER_N")
edit("src/common/batch_obs.c",'"inbox_read_consumed"','"inbox_read_consumed", "raft_tcp", "raft_rdma"')
edit("src/server/raft_host.c","                BO_COUNT(BO_WIRE_SENT);","""                BO_COUNT(BO_WIRE_SENT);
                BO_COUNT(pc->recv_chan == EFS_CONN_RDMA ? BO_RAFT_RDMA : BO_RAFT_TCP);""")

# Include the file setup as a timed create phase. The arm must actually
# move bytes on the selected channel, independently of its configuration.
p = "scripts/evidence/d173-batch/six.c"
edit(p, '#include <inttypes.h>', '#include <inttypes.h>\n#include "efs/rdma.h"\n#include <sys/resource.h>')
edit(p, '    if(published_client_start', '    if(efs_transport_startup("six")!=EFS_OK) return 1;\n    if(published_client_start')
edit(p, 'phase(FILES,writes,0)','phase(FILES,writes,1)')
edit(p, '    uint64_t wall=six_wall(),start=mono_ns();','''    struct efs_rdma_totals pre={0},post={0};
    struct rusage ru0,ru1;
    efs_rdma_totals(&pre);
    getrusage(RUSAGE_SELF,&ru0);
    uint64_t wall=six_wall(),start=mono_ns();''')
edit(p, '    six_snapshot(&after);','''    getrusage(RUSAGE_SELF,&ru1);
    efs_rdma_totals(&post);
    six_snapshot(&after);''')
edit(p, '    if (!measure) return 0;',r'''    if (!measure) return 0;
#define RDELTA(t) ((long long)(ru1.t.tv_sec-ru0.t.tv_sec)*1000000+ru1.t.tv_usec-ru0.t.tv_usec)
    uint64_t tx=post.data_frames_tx-pre.data_frames_tx,rx=post.data_frames_rx-pre.data_frames_rx;
    printf("matrix %u %s %"PRIu64" %"PRIu64" %"PRIu64" %"PRIu64" %"PRIu64" %lld %lld\n",
      round_no,jobs[op],tx,rx,post.data_bytes_tx-pre.data_bytes_tx,post.data_bytes_rx-pre.data_bytes_rx,
      post.credit_stalls-pre.credit_stalls,RDELTA(ru_utime),RDELTA(ru_stime));
    if(efs_rdma_transport()==EFS_TRANSPORT_RDMA ? (!tx || !rx) : (tx || rx)) return 1;
#undef RDELTA''')


for path, text in edits.items():
    path.write_text(text)
    print(path)
