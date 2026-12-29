# private, never committed: one line when a member's role or term in a group changes (to measure time without a leader)
p = 'src/server/raft_host.c'
s = open(p).read()
old = "        host_stop_leading(h, server_stop_requested());\n"
assert s.count(old) == 2
s = s.replace(old, old + """        {
            static uint64_t k_term[HOST_NGROUPS];
            static int k_lead[HOST_NGROUPS];
            for (unsigned k = 0; k < HOST_NGROUPS; k++) {
                if (!h->g[k].hosted || !h->g[k].r) continue;
                int lead = efs_raft_role(h->g[k].r) == EFS_RAFT_LEADER;
                uint64_t term = efs_raft_term(h->g[k].r);
                if (lead != k_lead[k] || term != k_term[k]) {
                    k_lead[k] = lead;
                    k_term[k] = term;
                    struct timespec ts; clock_gettime(CLOCK_REALTIME, &ts);
                    fprintf(stderr, "K395LEAD t=%lld.%03ld g=%u lead=%d term=%llu\\n", (long long)ts.tv_sec, ts.tv_nsec / 1000000, h->g[k].group, lead, (unsigned long long)term);
                }
            }
        }
""")
stamp = 'struct timespec kt; clock_gettime(CLOCK_REALTIME, &kt); '
old = "g->accept_handed = (uint8_t)(id + 1);\n"
assert s.count(old) == 1
s = s.replace(old, old + '                { ' + stamp + 'fprintf(stderr, "K395HAND t=%lld.%03ld g=%u to=%d\\n", (long long)kt.tv_sec, kt.tv_nsec / 1000000, g->group, id + 1); }\n')
open(p, 'w').write(s)
p = 'src/server/efsd.c'
s = open(p).read()
old = "    if (was != cause)\n"
assert s.count(old) == 1
s = s.replace(old, '    if (was != cause) { ' + stamp + 'fprintf(stderr, "K395ST t=%lld.%03ld %s\\n", (long long)kt.tv_sec, kt.tv_nsec / 1000000, cause ? "set" : "cleared"); }\n' + old)
open(p, 'w').write(s)
