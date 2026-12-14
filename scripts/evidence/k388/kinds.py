#!/usr/bin/env python3
# K388 EXPERIMENT, scratch tree only: a member prints the command kind of every Raft entry it applies (for cost.py).
p = 'src/server/raft_host.c'
t = open(p).read()
a = '''    rc = efs_kv_lsm_apply_room(h->kv, 0);
    if (rc != EFS_OK)
        return rc;
'''
i = t.index('static int host_apply(void *app')
j = t.index(a, i) + len(a)
t = t[:j] + '''    fprintf(stderr, "K388 apply g=%u cmd=%u\\n", (unsigned)g->group, (unsigned)cmd[0]);
''' + t[j:]
open(p, 'w').write(t)
