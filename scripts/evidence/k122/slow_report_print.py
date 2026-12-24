# scratch, K122: print the REPORT loop's split for a slow call that did not hit the budget. Not for landing.
p='src/client/write.c'; s=open(p).read()
a='    efs_client_rpc_set_deadline_ms(outer);\n    if (hit_budget) {\n'
assert s.count(a)==1
s=s.replace(a,'''    efs_client_rpc_set_deadline_ms(outer);
    if (!hit_budget && sync && report_clock_ms() - budget0 > 2000)
        fprintf(stderr, "report-slow ino=%llu rounds=%d stale=%d busy=%d ms=%llu rpc_ms=%llu replay_ms=%llu "
                "sleep_ms=%llu recs=%u rc=%d\\n", (unsigned long long)only_ino, rounds, nstale, nbusy,
                (unsigned long long)(report_clock_ms() - budget0), (unsigned long long)t_rpc_ms,
                (unsigned long long)t_replay_ms, (unsigned long long)t_sleep_ms, cn, rc);
    if (hit_budget) {
''')
open(p,'w').write(s)
