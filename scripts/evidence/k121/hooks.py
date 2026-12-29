# K121 step 2: three test-only holds (EFS_FAULTS), the same edit on 1.0.1 and on the trial.
import sys, pathlib
root = pathlib.Path(sys.argv[1])
def edit(rel, old, new, count=1):
    p = root / rel; s = p.read_text()
    assert s.count(old) == count, (rel, old, s.count(old))
    p.write_text(s.replace(old, new))

h = 'src/server/raft_host.c'
if 'EFS_FAULT_TRUNC_KEEP_CALLER' not in (root / h).read_text():   # 1.0.1 has no such arm
    edit(h, '{\n    if (!efs_tls_req_conn || !efs_conn_peer_closed(efs_tls_req_conn))\n        return 0;\n    APPLY_LOG("raft-host: truncate abandoned',
            '{\n#if EFS_FAULTS\n    if (getenv("EFS_FAULT_TRUNC_KEEP_CALLER"))\n        return 0;\n#endif\n    if (!efs_tls_req_conn || !efs_conn_peer_closed(efs_tls_req_conn))\n        return 0;\n    APPLY_LOG("raft-host: truncate abandoned')
# A REPORT record that is packed and not yet proposed.
edit(h, '            rc = host_pub_pack(h, &recs[i], size, &hint, 1, cached, session, 0, cmd, &clen,\n                               &lg);\n',
        '            rc = host_pub_pack(h, &recs[i], size, &hint, 1, cached, session, 0, cmd, &clen,\n                               &lg);\n#if EFS_FAULTS\n            if (rc == EFS_OK && clen)\n                host_fault_hold_file("EFS_FAULT_REPORT_HOLD_APPEND_FILE");\n#endif\n')
edit(h, '                    rc = host_pub_pack(h, &recs[j], size, &hint, 1, cached, session, 0,\n                                       u->cmd[u->n], &clen, &u->group[u->n]);\n',
        '                    rc = host_pub_pack(h, &recs[j], size, &hint, 1, cached, session, 0,\n                                       u->cmd[u->n], &clen, &u->group[u->n]);\n#if EFS_FAULTS\n                    if (rc == EFS_OK && clen)\n                        host_fault_hold_file("EFS_FAULT_REPORT_HOLD_APPEND_FILE");\n#endif\n')
edit('src/client/efs_fuse/delegation.c',
     'static int cancel_barrier(const struct barrier_cleanup *c, uint64_t until)\n{\n',
     'static int cancel_barrier(const struct barrier_cleanup *c, uint64_t until)\n{\n#if EFS_FAULTS\n    const char *block = getenv("EFS_FAULT_BARRIER_CANCEL_BLOCK_FILE"); /* K121: the END does not get out */\n    if (block && access(block, F_OK) == 0)\n        return EFS_ERR_NO_QUORUM;\n#endif\n')
print('patched', root)
edit('src/client/efs_fuse/delegation.c',
     '                                         EFS_DELEG_BARRIER_CANCEL, v.revision, 0);\n    } while (until && rc == EFS_ERR_STALE);\n',
     '                                         EFS_DELEG_BARRIER_CANCEL, v.revision, 0);\n    } while (until && rc == EFS_ERR_STALE);\n#if EFS_FAULTS\n    fprintf(stderr, "K121 barrier END ino=%llu rc=%d\\n", (unsigned long long)c->ino, rc); /* did it get out */\n#endif\n')
