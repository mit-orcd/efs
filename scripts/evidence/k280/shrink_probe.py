#!/usr/bin/env python3
"""K280 second case: usage: shrink_probe.py TREE (a scratch copy). Members print when a full truncate history refuses an
entry and which row refuses a lane's truncate sweep; the client prints each SETATTR size answer with its time."""
import sys
from pathlib import Path

t = Path(sys.argv[1])


def edit(path, old, new, n=1):
    p = t / path
    s = p.read_text()
    assert s.count(old) == n, (path, old, s.count(old))
    p.write_text(s.replace(old, new))


edit('include/efs/fence_view.h', 'static inline int efs_fence_history_append(',
     '#include <stdio.h>\nstatic inline int efs_fence_history_append(')
edit('include/efs/fence_view.h', '    if (h->count == EFS_FENCE_HISTORY_MAX)\n        return EFS_ERR_BUSY;',
     '    if (h->count == EFS_FENCE_HISTORY_MAX) {\n        fprintf(stderr, "k280 history-full append count=%u first=%llu\\n", '
     'h->count, (unsigned long long)h->entries[0].size);\n        return EFS_ERR_BUSY;\n    }')
edit('include/efs/fence_view.h', '    if (next.count == EFS_FENCE_HISTORY_MAX)\n        return EFS_ERR_BUSY;',
     '    if (next.count == EFS_FENCE_HISTORY_MAX) {\n        fprintf(stderr, "k280 history-full pruned count=%u\\n", next.count);\n'
     '        return EFS_ERR_BUSY;\n    }')
edit('src/meta/meta_apply/tsweep.c', '        rc = packed_retirement_commit(kv, ino, gen, &retirement, pg->it, n, SWEEP_ITEMS);\n',
     '        rc = packed_retirement_commit(kv, ino, gen, &retirement, pg->it, n, SWEEP_ITEMS);\n'
     '        if (rc != EFS_OK)\n            for (uint32_t k = 0; k < n; k++)\n'
     '                if (meta_write_check(kv, pg->it[k].key, pg->it[k].klen) != EFS_OK)\n'
     '                    fprintf(stderr, "k280 sweep refused lane=%u item=%u/%u kind=%u changed=%u\\n", lane, k, n, '
     'pg->it[k].key[2], changed);\n')
edit('src/client/ops.c', '        rc = efs_client_rpc_setattr(g_client.export_id, ino,\n                                    EFS_SETATTR_SIZE',
     '        struct timespec k0, k1;\n        clock_gettime(CLOCK_MONOTONIC, &k0);\n'
     '        rc = efs_client_rpc_setattr(g_client.export_id, ino,\n                                    EFS_SETATTR_SIZE')
edit('src/client/ops.c', '        if (rc != EFS_ERR_STALE || !efs_client_rpc_deadline_ms() ||\n            efs_client_rpc_past_deadline())\n            break;\n    }\n    if (rc != EFS_OK) {\n        g_client.last_err = rc;',
     '        clock_gettime(CLOCK_MONOTONIC, &k1);\n        if (rc != EFS_OK || k1.tv_sec - k0.tv_sec > 0)\n'
     '            fprintf(stderr, "k280 setattr size=%llu rc=%d ms=%lld\\n", (unsigned long long)size, rc,\n'
     '                    (long long)(k1.tv_sec - k0.tv_sec) * 1000 + (k1.tv_nsec - k0.tv_nsec) / 1000000);\n'
     '        if (rc != EFS_ERR_STALE || !efs_client_rpc_deadline_ms() ||\n            efs_client_rpc_past_deadline())\n            break;\n    }\n    if (rc != EFS_OK) {\n        g_client.last_err = rc;')
