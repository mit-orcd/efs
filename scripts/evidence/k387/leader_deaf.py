#!/usr/bin/env python3
"""Does a Raft leader that hears nothing back step down? (scratch, never for merge)

Appends one case to the tree's tests/test_raft.c. Run at a tree root, then
  make tests/test_raft && tests/test_raft test_leader_deaf
Three voters elect; every message TO the leader is dropped (its appends and heartbeats still arrive), one command is
proposed and all three tick 3000 times. It prints what each member is. `both` is the control: the leader's own messages
are dropped too, and the followers must elect."""
from pathlib import Path

p = Path('tests/test_raft.c')
s = p.read_text()
case = r'''static void test_leader_deaf(void)
{
    for (int both = 0; both < 2; both++) {
        struct net n;
        struct efs_raft_store *st[3];
        struct app app[3];
        struct efs_raft_cfg cfg;
        boot_n(&n, st, app, &cfg, 3, 0x7);
        CHECK(elect(&n, 40) == 1, "deaf fixture elected");
        int lid = leader_id(&n);
        if (lid < 0) { free_n(&n, st, 3); return; }
        for (int t = 0; t < 100; t++)
            for (int i = 0; i < 3; i++) efs_raft_tick(n.r[i]);
        uint64_t term = efs_raft_term(n.r[lid]), commit = efs_raft_commit(n.r[lid]), idx = 0;
        n.drop[lid] = 1;
        n.isolate[lid] = both;
        int rc = efs_raft_propose(n.r[lid], (const uint8_t *)"x", 1, &idx);
        for (int t = 0; t < 3000; t++)
            for (int i = 0; i < 3; i++) efs_raft_tick(n.r[i]);
        printf("deaf%s: leader %d term %llu commit %llu before; propose rc=%d index=%llu\n", both ? " and mute" : "",
               lid, (unsigned long long)term, (unsigned long long)commit, rc, (unsigned long long)idx);
        for (int i = 0; i < 3; i++)
            printf("  member %d role=%s term=%llu commit=%llu\n", i,
                   efs_raft_role(n.r[i]) == EFS_RAFT_LEADER ? "leader" : "not-leader",
                   (unsigned long long)efs_raft_term(n.r[i]), (unsigned long long)efs_raft_commit(n.r[i]));
        free_n(&n, st, 3);
    }
}

'''
a = 'static int run_case(const char *name)'
assert s.count(a) == 1
s = s.replace(a, case + a)
a = '        RUN(test_wall_heartbeat_coarse_pump);\n'
assert s.count(a) == 1
s = s.replace(a, '        RUN(test_leader_deaf);\n' + a)
p.write_text(s)
print('case test_leader_deaf added')
