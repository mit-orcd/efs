import sys
root = sys.argv[1]
def patch(p, pairs):
    s = open(p).read()
    for a, b, n in pairs:
        assert s.count(a) == n, (p, a, s.count(a))
        s = s.replace(a, b)
    open(p, 'w').write(s)
patch(root + '/src/client/write.c', [("""    efs_client_rpc_set_deadline_ms(outer);
    if (hit_budget) {
""", """    efs_client_rpc_set_deadline_ms(outer);
    if (rounds > 8) /* private K122 diagnostic, not for landing */
        fprintf(stderr, "k122-diag: sync=%d rounds=%d nstale=%d nbusy=%d rc=%d loop_ms=%llu rpc_ms=%llu "
                "replay_ms=%llu sleep_ms=%llu slot_waited_ms=%llu\\n", sync, rounds, nstale, nbusy, rc,
                (unsigned long long)(sync ? report_clock_ms() - budget0 : 0), (unsigned long long)t_rpc_ms,
                (unsigned long long)t_replay_ms, (unsigned long long)t_sleep_ms, (unsigned long long)slot_waited);
    if (hit_budget) {
""", 1)])
h = root + '/scripts/evidence/task-gb/same_chunk_writers.py'
patch(h, [("inflight, slow = {}, []", "inflight, slowc = {}, []", 1), ("slow.append(", "slowc.append(", 1), ("locals().get('slow', [])", "slowc", 1)])
