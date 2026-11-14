#!/usr/bin/env python3
"""K121 review round 2, N1: timestamp the phases of a multi-lane truncate. Measurement only; edits a COPY of the tree.

usage: truncate_phases_patch.py <tree>   then, in <tree>: make tests/faults/efsd efs-fuse, and run
       TMPDIR=<dir> python3 scripts/evidence/k121/truncate_phases.py <lanes> [same|split] [0|1]   (GAP=<s> spaces the calls)

Adds `tcost <phase> <us>` lines on stderr of the member that runs the truncate: attempt, pins-start, prepared, close-submit and
close-done (a TXN_BATCH submit), pi-batch / pi-trunc (host_propose_impl entered for a TXN_BATCH / a TRUNCATE), pi-appended,
pi-synced (the disk sync wait of that proposal), batch-proposed, pins-applied, entry-start, entry-proposed, entry-applied,
resolved. Never applied to the committed src/."""
import os, sys
os.chdir(sys.argv[1])
def step1():
    global s
    import sys
    p='src/server/raft_host.c'
    s=open(p).read()
    def rep(a,b):
        global s
        assert s.count(a)==1,(a,s.count(a)); s=s.replace(a,b)
    rep("static void host_truncate_lazy(efs_ino_t ino, uint64_t size, uint64_t mtime,","#define TC(w) fprintf(stderr, \"tcost %s %llu\\n\", w, (unsigned long long)now_us_())\nstatic void host_truncate_lazy(efs_ino_t ino, uint64_t size, uint64_t mtime,")
    rep("        captured = rc == EFS_OK;\n","        TC(\"attempt\");\n        captured = rc == EFS_OK;\n")
    rep("            /* One TXN_BATCH of exact-value PREPAREs for the other group's lanes, one wait. */","            TC(\"pins-start\");\n            /* One TXN_BATCH of exact-value PREPAREs for the other group's lanes, one wait. */")
    rep("            host_txn_batch_drop(&pctx.batch);\n            {\n                int w = host_wait_refs(h, pctx.refs, pctx.nrefs, &hint);","            host_txn_batch_drop(&pctx.batch);\n            TC(\"batch-proposed\");\n            {\n                int w = host_wait_refs(h, pctx.refs, pctx.nrefs, &hint);")
    rep("            APPLY_LOG(\"raft-host: truncate pinned ino=","            TC(\"pins-applied\");\n            APPLY_LOG(\"raft-host: truncate pinned ino=")
    rep("        rc = host_propose(h, g, cmd, clen, &idx, &term, &hint);\n        if (rc == EFS_OK)\n            rc = host_wait_verdict(h, g, idx, term, &hint);\n#if EFS_FAULTS\n        if (rc == EFS_OK)\n            host_fault_dup_entry(h, g, cmd, clen, \"truncate\");",
        "        TC(\"entry-start\");\n        rc = host_propose(h, g, cmd, clen, &idx, &term, &hint);\n        TC(\"entry-proposed\");\n        if (rc == EFS_OK)\n            rc = host_wait_verdict(h, g, idx, term, &hint);\n        TC(\"entry-applied\");\n#if EFS_FAULTS\n        if (rc == EFS_OK)\n            host_fault_dup_entry(h, g, cmd, clen, \"truncate\");")
    rep("                (void)host_resize_resolve_at(&rctx, &txid, &pins, efs_kv_inode_shard(ino), decided);\n        }\n        if (rc != EFS_ERR_STALE","                (void)host_resize_resolve_at(&rctx, &txid, &pins, efs_kv_inode_shard(ino), decided);\n            TC(\"resolved\");\n        }\n        if (rc != EFS_ERR_STALE")
    open(p,'w').write(s)

def step2():
    global s
    p="src/server/raft_host.c"
    s=open(p).read()
    def rep(a,b):
        global s
        assert s.count(a)==1,(a,s.count(a)); s=s.replace(a,b)
    rep("rc = host_mtime_prepare(&pctx, &txid, &plan->parts, &plan->pins[i]);\n            if (rc == EFS_OK)\n                rc = host_txn_batch_flush(h, &pctx.batch, &hint);","rc = host_mtime_prepare(&pctx, &txid, &plan->parts, &plan->pins[i]);\n            TC(\"prepared\");\n            if (rc == EFS_OK)\n                rc = host_txn_batch_flush(h, &pctx.batch, &hint);")
    rep("    b->submitted = 1;\n    rc = n == 1 ? host_txn_batch_submit(","    b->submitted = 1;\n    TC(\"close-submit\");\n    rc = n == 1 ? host_txn_batch_submit(")
    rep("    free(cmd);\n    if (rc == EFS_OK)\n        ++*b->nrefs;\n    return rc;\n}\n\nstatic int host_txn_batch_add(","    TC(\"close-done\");\n    free(cmd);\n    if (rc == EFS_OK)\n        ++*b->nrefs;\n    return rc;\n}\n\nstatic int host_txn_batch_add(")
    m="#define TC(w) fprintf(stderr, \"tcost %s %llu\\n\", w, (unsigned long long)now_us_())\n"
    s=s.replace(m,"")
    i=s.index("static int host_txn_batch_close(")
    s=s[:i]+m+s[i:]
    open(p,"w").write(s)

def step3():
    global s
    p="src/server/raft_host.c"
    s=open(p).read()
    def rep(a,b):
        global s
        assert s.count(a)==1,(a,s.count(a)); s=s.replace(a,b)
    # move macro to top
    m="#define TC(w) fprintf(stderr, \"tcost %s %llu\\n\", w, (unsigned long long)now_us_())\n"
    s=s.replace(m,"")
    i=s.index("static int host_propose_impl(")
    s=s[:i]+m+s[i:]
    rep("    struct efs_msg_raft_mkfs_reply rep;\n\n    if (term)\n        *term = 0;\n    /* W140: never append a tag the apply cannot handle. */","    struct efs_msg_raft_mkfs_reply rep;\n\n    if (cmd[0] == EFS_MD_CMD_TXN_BATCH || cmd[0] == EFS_MD_CMD_TRUNCATE) TC(cmd[0] == EFS_MD_CMD_TXN_BATCH ? \"pi-batch\" : \"pi-trunc\");\n    if (term)\n        *term = 0;\n    /* W140: never append a tag the apply cannot handle. */")
    rep("            host_publish_group(h, group);\n            if (wp0) wprof_add(WP_APPEND, wprof_now() - wpt);\n            pthread_mutex_unlock(&h->mu);\n            propose_q_sub();\n            if (quiet == 1 && rc == EFS_OK) {","            host_publish_group(h, group);\n            if (wp0) wprof_add(WP_APPEND, wprof_now() - wpt);\n            pthread_mutex_unlock(&h->mu);\n            propose_q_sub();\n            if (cmd[0] == EFS_MD_CMD_TXN_BATCH || cmd[0] == EFS_MD_CMD_TRUNCATE) TC(\"pi-appended\");\n            if (quiet == 1 && rc == EFS_OK) {")
    rep("                rc = efs_raft_disk_sync_release_wait(h->disk);\n","                rc = efs_raft_disk_sync_release_wait(h->disk);\n                if (cmd[0] == EFS_MD_CMD_TXN_BATCH || cmd[0] == EFS_MD_CMD_TRUNCATE) TC(\"pi-synced\");\n")
    open(p,"w").write(s)

step1()
step2()
step3()
