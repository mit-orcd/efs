from pathlib import Path
p = Path('src/server/raft_host.c')
s = p.read_text()
old = """    int decision = EFS_TXN_UNDECIDED;

    if (rc == EFS_ERR_PROTO && efs_txn_decision_get(h->kv, coord, t, &decision) == EFS_OK &&
        decision == EFS_TXN_ABORT)
        rc = EFS_ERR_BUSY;
    return rc;
}
"""
new = """    int decision = EFS_TXN_UNDECIDED;

    if (rc == EFS_ERR_PROTO) { /* probe: the local record before and after a read index of the coordinator's group */
        int hint = -1, before = EFS_TXN_UNDECIDED;
        int brc = efs_txn_decision_get(h->kv, coord, t, &before);
        int ri = host_read_index(h, efs_raft_shard_group(coord), &hint);
        int grc = efs_txn_decision_get(h->kv, coord, t, &decision);

        fprintf(stderr, "probe: aborted_busy before rc=%d d=%d read_index=%d after rc=%d d=%d\\n", brc, before, ri, grc,
                decision);
        if (ri == EFS_OK && grc == EFS_OK && decision == EFS_TXN_ABORT)
            rc = EFS_ERR_BUSY;
    }
    return rc;
}
"""
assert s.count(old) == 1
p.write_text(s.replace(old, new))
