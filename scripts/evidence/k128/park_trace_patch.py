'''K128 park round, measurement only (not part of the product): patch a tree's raft_host.c to print trace lines.
usage: park_trace_patch.py TREE [base]   base: only the per-REPORT line (a tree without the park).
Lines: `K128-OBS report` per REPORT entering server_raft_host_report_receipted; with the park also
`K128-OBS park_us=N timeout=0|1 budget_ms=B` per finished park and `K128-OBS capped` per cap refusal.
scripts/evidence/k121/utimens_cost.py counts them from the node logs.'''
import sys
p=sys.argv[1]+'/src/server/raft_host.c'
base=sys.argv[2:]==['base']
s=open(p).read()
def rep(a,b):
    global s
    assert s.count(a)==1,(a[:50],s.count(a)); s=s.replace(a,b)
if not base: rep("    uint64_t end = host_park_now_ns() + (uint64_t)budget * 1000000ull;\n    pthread_mutex_lock(&g_park.mu);\n    if (g_park.closed || g_park.parked >= HOST_PARK_CAP) {\n        g_park.capped++;","    uint64_t end = host_park_now_ns() + (uint64_t)budget * 1000000ull, t_p = host_park_now_ns();\n    int to_flag = 0;\n    unsigned long w0 = g_obs_wakes;\n    pthread_mutex_lock(&g_park.mu);\n    if (g_park.closed || g_park.parked >= HOST_PARK_CAP) {\n        fprintf(stderr, \"K128-OBS capped\\n\");\n        g_park.capped++;")
if not base: rep("            g_park.timeouts++;\n            break;","            g_park.timeouts++;\n            to_flag = 1;\n            break;")
if not base: rep("    __atomic_sub_fetch(&g_park.parked, 1, __ATOMIC_SEQ_CST);\n    pthread_mutex_unlock(&g_park.mu);","    __atomic_sub_fetch(&g_park.parked, 1, __ATOMIC_SEQ_CST);\n    fprintf(stderr, \"K128-OBS park_us=%llu timeout=%d still=%d wakes=%lu budget_ms=%u\\n\", (unsigned long long)((host_park_now_ns() - t_p) / 1000), to_flag, efs_txn_key_exclusive(h->kv, key, klen) == EFS_ERR_BUSY, g_obs_wakes - w0, budget);\n    pthread_mutex_unlock(&g_park.mu);")
rep("    struct host_report_call call = {recs, count, irecs, ino_count, flags, session, pubid, out};\n    struct efs_receipt_key k;","    struct host_report_call call = {recs, count, irecs, ino_count, flags, session, pubid, out};\n    fprintf(stderr, \"K128-OBS report\\n\");\n    struct efs_receipt_key k;")

# wake counter: wakes seen while a park waited
if not base:
    rep("static void host_park_wake(void)\n{","static unsigned long g_obs_wakes;\nstatic void host_park_wake(void)\n{")
    rep("    pthread_mutex_lock(&g_park.mu);\n    pthread_cond_broadcast(&g_park.cv);\n    pthread_mutex_unlock(&g_park.mu);\n}\n\nstatic void host_park_set_closed","    pthread_mutex_lock(&g_park.mu);\n    g_obs_wakes++;\n    pthread_cond_broadcast(&g_park.cv);\n    pthread_mutex_unlock(&g_park.mu);\n}\n\nstatic void host_park_set_closed")

# per-iteration lines (debug of a long park): after each wait returns
if not base:
    rep("        pthread_cond_timedwait(&g_park.cv, &g_park.mu, &abs);\n#endif","        pthread_cond_timedwait(&g_park.cv, &g_park.mu, &abs);\n#endif\n        fprintf(stderr, \"K128-OBS iter t=%llu us busy=%d\\n\", (unsigned long long)((host_park_now_ns() - t_p) / 1000), efs_txn_key_exclusive(h->kv, key, klen) == EFS_ERR_BUSY);")
open(p,'w').write(s)
