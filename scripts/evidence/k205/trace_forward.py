#!/usr/bin/env python3
"""python3 trace_forward.py <tree>: add the K205 diagnostic line to a copy of the tree's src/server/raft_host.c.

Evidence runs only; not for a commit to src/ (the unit tests that slice these two functions do not stub it).
  raft-host: forward-slow cmd=  sub=  group= to= ms= rc= reply= leader_sent= leader_now= resend=
      one forwarded raft command that took 1 s or more, or ended not OK. cmd and sub are the command's first two bytes (cmd 0 = empty,
      a ReadIndex; for cmd 88, TXN_BATCH, sub is 5 PREPARE, 7 RESOLVE, 8 DROP); to/leader_* are raft ids (member N is raft id N-1, -1 none); rc is the transport result,
      reply the receiver's; resend=1 when host_remote_cmd_impl picks a member and sends again.
  raft-host: forward-slow rpc=  to= ms= rc=
      one forwarded inode RPC (host_inode_rpc_peer) that took 1 s or more.
  raft-host: truncate-end ino= rc= ms=
      a shrinking or growing truncate handler that ended not OK, or after 1 s or more.
"""
import sys
from pathlib import Path

path = Path(sys.argv[1]) / 'src/server/raft_host.c'
text = path.read_text()


def replace_once(old, new):
    global text
    assert text.count(old) == 1, old
    text = text.replace(old, new)


replace_once('''        rc = host_rpc_submit(h, rid, group, cmd, clen, rep, io_ms);
        if (rc != EFS_OK) {
''', '''        int led = host_local_leader(h, group);
        uint64_t t0 = now_us_();
        rc = host_rpc_submit(h, rid, group, cmd, clen, rep, io_ms);
        uint64_t us = now_us_() - t0;
        if (us >= 1000000ull || rc != EFS_OK || rep->rc != EFS_OK)
            efs_telemetry_log(0,
                    "raft-host: forward-slow cmd=%u sub=%u group=%u to=%d ms=%llu rc=%d reply=%d leader_sent=%d leader_now=%d resend=%d\\n",
                    clen ? cmd[0] : 0u, clen > 1 ? cmd[1] : 0u, group, rid, (unsigned long long)(us / 1000ull), rc,
                    rc == EFS_OK ? rep->rc : 0, led, host_local_leader(h, group),
                    (rc != EFS_OK || rep->rc == EFS_ERR_NOT_PRIMARY) && !host_past_deadline(&end));
        if (rc != EFS_OK) {
''')
replace_once('''    if (efs_conn_send_msg(pc, req_type, req, reqlen) != 0) {
        server_peer_conn_drop(host, port, pc);
        return -1;
    }
    if (efs_conn_recv_msg(pc, &rtype, &reply, &rlen) != 0) {
        server_peer_conn_drop(host, port, pc);
''', '''    uint64_t t0 = now_us_();
    int io = efs_conn_send_msg(pc, req_type, req, reqlen);
    if (io == 0)
        io = efs_conn_recv_msg(pc, &rtype, &reply, &rlen);
    uint64_t us = now_us_() - t0;
    if (us >= 1000000ull)
        efs_telemetry_log(0, "raft-host: forward-slow rpc=%u to=%d ms=%llu rc=%d\\n",
                req_type, rid, (unsigned long long)(us / 1000ull), io);
    if (io != 0) {
        server_peer_conn_drop(host, port, pc);
''')
replace_once('''    free(plan);
    if (rc != EFS_OK)
        APPLY_LOG("raft-host: truncate not applied ino=%llu rc=%d\\n",
                  (unsigned long long)ino, rc);
''', '''    free(plan);
    if (rc != EFS_OK || now_us_() - k205_t0 >= 1000000ull)
        efs_telemetry_log(0, "raft-host: truncate-end ino=%llu rc=%d ms=%llu\\n",
                  (unsigned long long)ino, rc, (unsigned long long)((now_us_() - k205_t0) / 1000ull));
''')
replace_once('''    for (int attempt = 0; attempt < HOST_TRUNC_LAZY_TRIES; attempt++) {
''', '''    uint64_t k205_t0 = now_us_();
    for (int attempt = 0; attempt < HOST_TRUNC_LAZY_TRIES; attempt++) {
''')
path.write_text(text)
print('traced', path)
