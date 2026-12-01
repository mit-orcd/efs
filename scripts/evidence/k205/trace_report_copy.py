#!/usr/bin/env python3
"""python3 trace_report_copy.py <tree>: add the K205 log lines for a held size report (REPORT_PUBLISH) to a copy of the
tree's src/server/raft_host.c and handler.c. Evidence runs only; apply after trace_forward.py, never commit the result.
  raft-host: k205-report enter    group= fwd= len= sum= view_role= view_leader= applied=   a member starts to serve a
      forwarded or local submit of the command (role as in the published view; sum is FNV-1a of the command bytes)
  raft-host: k205-report body     sum= at= <hex>                 the same submit's command bytes, 64 per line
  raft-host: k205-report appended group= sum= rc= idx= term=     the leader's log took (or refused) the command
  raft-host: k205-report apply    group= len= sum= rc=           the apply's verdict, on each member
  handler: k205-report answer     rc= hint= idx= term= sender_closed=     what the submit answered
  meta: k205-report ticket        seq= rc= state=                the PUT ticket each publish apply found (also in
      src/meta/meta_apply/publish.c; state: include/efs/put_ticket.h, 2 published, 4 retired)
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])


def edit(name, pairs):
    path = tree / name
    text = path.read_text()
    for old, new in pairs:
        assert text.count(old) == 1, (name, old)
        text = text.replace(old, new)
    path.write_text(text)
    print('traced', path)


def appended(call):
    return (call, call + '''
            if (clen && cmd[0] == EFS_MD_CMD_REPORT_PUBLISH)
                efs_telemetry_log(0, "raft-host: k205-report appended group=%u sum=%016llx rc=%d idx=%llu term=%llu\\n",
                        group, k205_sum(cmd, clen), rc, (unsigned long long)(idx ? *idx : 0),
                        (unsigned long long)efs_raft_term(r));''')


edit('src/server/raft_host.c', [
    ('static int apply_report_publish_cmd(struct efs_raft_host *h, const uint8_t *cmd,',
     '''static unsigned long long k205_sum(const uint8_t *p, uint32_t n)
{
    uint64_t s = 1469598103934665603ull;
    for (uint32_t i = 0; i < n; i++)
        s = (s ^ p[i]) * 1099511628211ull;
    return s;
}

static int apply_report_publish_cmd(struct efs_raft_host *h, const uint8_t *cmd,'''),
    ('        return apply_report_publish_cmd(h, cmd, clen, group);',
     '''        int k205_rc = apply_report_publish_cmd(h, cmd, clen, group);
        efs_telemetry_log(0, "raft-host: k205-report apply group=%u len=%u sum=%016llx rc=%d\\n",
                group, clen, k205_sum(cmd, clen), k205_rc);
        return k205_rc;'''),
    ('    if(efs_md_cmd_retired(cmd,clen)) {out->rc=EFS_ERR_UNSUPPORTED;return;}\n',
     '''    if(efs_md_cmd_retired(cmd,clen)) {out->rc=EFS_ERR_UNSUPPORTED;return;}
    if (clen && cmd[0] == EFS_MD_CMD_REPORT_PUBLISH) {
        struct host_view k205_v;
        host_view_get(&h->gv, group, &k205_v);
        efs_telemetry_log(0, "raft-host: k205-report enter group=%u fwd=%d len=%u sum=%016llx view_role=%d "
                "view_leader=%d applied=%llu\\n", group, host_serving_forward, clen, k205_sum(cmd, clen),
                k205_v.has ? (int)k205_v.role : -1, k205_v.has ? k205_v.leader : -1,
                (unsigned long long)(k205_v.has ? k205_v.applied : 0));
        for (uint32_t k205_at = 0; k205_at < clen; k205_at += 64) {
            char k205_hex[129] = {0};
            for (uint32_t i = 0; i < 64 && k205_at + i < clen; i++)
                snprintf(k205_hex + 2 * i, 3, "%02x", cmd[k205_at + i]);
            efs_telemetry_log(0, "raft-host: k205-report body sum=%016llx at=%u %s\\n", k205_sum(cmd, clen),
                    k205_at, k205_hex);
        }
    }
'''),
    appended('            rc = efs_raft_propose_local(r, cmd, clen, idx);'),
    appended('            rc = efs_raft_propose(r, cmd, clen, idx);'),
])
TICKET = '''    rc = efs_put_ticket_state(kv, &ticket, &state);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_ERR_STALE; /* never admitted: no unticketed publication */'''
edit('src/meta/meta_apply/publish.c', [
    (TICKET, TICKET.replace('&state);\n', '''&state);
    fprintf(stderr, "meta: k205-report ticket seq=%llu rc=%d state=%u\\n", (unsigned long long)p->put_id.seq, rc,
            rc == EFS_OK ? state : 0u);
''')),
])
edit('src/server/handler.c', [
    ('''                server_raft_host_submit(payload, payload_len, &r);
            else
                server_raft_host_mkfs(&r);
''', '''                server_raft_host_submit(payload, payload_len, &r);
            else
                server_raft_host_mkfs(&r);
            if (payload_len >= 2 && ((const uint8_t *)payload)[1] == EFS_MD_CMD_REPORT_PUBLISH)
                efs_telemetry_log(0, "handler: k205-report answer rc=%d hint=%d idx=%llu term=%llu sender_closed=%d\\n",
                        r.rc, r.leader_hint, (unsigned long long)r.index, (unsigned long long)r.term,
                        efs_conn_peer_closed(conn));
'''),
])
