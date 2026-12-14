"""K395 diagnostic only, never committed into the product: `python3 dial_rx.py TREE` adds to TREE/src/server/raft_host.c a line per new raft
dial and dropped raft connection, the step a failed peer dial stopped at (connect or declare), and every 2 s the raft frames received per group and type (`k395diag:`).
Applied to devel a732456d14 for the 48-copy table and the first `sixcut` series."""
import sys,os
os.chdir(sys.argv[1])
p='src/server/raft_host.c'
s=open(p).read()
def edit(a,b):
    global s
    assert s.count(a)==1,a[:60]; s=s.replace(a,b)
# sender: every new dial to a peer and every dropped conn
edit('        if (!tx->conn)\n            tx->conn = server_peer_conn_new(host, port);\n        pc = tx->conn;\n',
'''        if (!tx->conn) {
            tx->conn = server_peer_conn_new(host, port);
            static __thread unsigned dn;
            if (dn < 5 || dn % 100 == 0) efs_telemetry_log(0, "k395diag: dial to=%d ok=%d n=%u first=%u/%u\\n", tx->peer + 1, tx->conn != NULL, dn, n ? bufs[0][0] : 0, n ? bufs[0][1] : 0); dn++;
        }
        pc = tx->conn;
''')
edit('            __atomic_add_fetch(&tx->st_fail, (uint64_t)(n - acked), __ATOMIC_RELAXED);\n            efs_conn_destroy(pc);',
'''            __atomic_add_fetch(&tx->st_fail, (uint64_t)(n - acked), __ATOMIC_RELAXED);
            efs_telemetry_log(0, "k395diag: conn dropped to=%d sent=%d acked=%d n=%d errno=%d\\n", tx->peer + 1, sent, acked, n, errno);
            efs_conn_destroy(pc);''')
# receiver: per group and type counts, one line a second
edit('    if (host_read_control(h,payload,plen)) return EFS_OK;\n    pthread_mutex_lock(&h->inbox_mu);\n',
'''    {
        static uint64_t said; static unsigned cnt[4][16];
        uint64_t now = now_us_();
        __atomic_add_fetch(&cnt[payload[1] & 3][payload[0] & 15], 1, __ATOMIC_RELAXED);
        if (now - said >= 2000000) {
            char l[400]; int o = 0; said = now;
            for (int g = 0; g < 4; g++) for (int t = 0; t < 16; t++) { unsigned c = __atomic_exchange_n(&cnt[g][t], 0, __ATOMIC_RELAXED); if (c && o < 360) o += snprintf(l + o, sizeof l - o, " g%d/t%d=%u", g, t, c); }
            efs_telemetry_log(0, "k395diag: rx%s\\n", o ? l : " none");
        }
    }
    if (host_read_control(h,payload,plen)) return EFS_OK;
    pthread_mutex_lock(&h->inbox_mu);
''')
open(p,'w').write(s)

# peer_pool.c: which step of a failed daemon-to-daemon dial returned (connect, or the protocol declaration after it)
p='src/server/peer_pool.c'
s=open(p).read()
edit('    int fd = efs_connect_tcp(host, port);\n    if (fd < 0)\n        return NULL;\n',
     '    int fd = efs_connect_tcp(host, port);\n    if (fd < 0) {\n        efs_telemetry_log(0, "k395diag: setup fail at=connect port=%u errno=%d\\n", port, errno);\n        return NULL;\n    }\n')
edit('    if (efs_conn_declare_server(nc) != EFS_OK) {\n',
     '    int drc = efs_conn_declare_server(nc);\n    if (drc != EFS_OK) {\n        efs_telemetry_log(0, "k395diag: setup fail at=declare port=%u rc=%d errno=%d\\n", port, drc, errno);\n')
open(p,'w').write(s)
