#!/usr/bin/env python3
"""K563 probe build: python3 probe.py TREE patches TREE/src/server/raft_host.c (8bf5a1cf3fb3) in place; test only.
At start it prints the loaded applied index and the one the log allows; while running, a thread compares each group's
published durable KV cursor with the last log index the fsync covers, every 200 us."""
import sys
p = sys.argv[1] + '/src/server/raft_host.c'
s = open(p).read()


def put(before, new):
    global s
    assert s.count(before) == 1, before
    s = s.replace(before, new + before)


put('            if (efs_raft_applied(h->g[gi].r)<applied) return EFS_ERR_PROTO;\n',
    '            fprintf(stderr, "K563PROBE group=%u loaded applied=%llu, log ends at or applies to %llu\\n",\n'
    '                    h->g[gi].group, (unsigned long long)applied, (unsigned long long)efs_raft_applied(h->g[gi].r));\n'
    '            { uint8_t k_[7], v_[16]; uint32_t n_ = sizeof(v_); host_kv_cursor(h->g[gi].group, 0, k_, v_);\n'
    '              fprintf(stderr, "K563PROBE group=%u KV row=%llu log cut at %llu\\n", h->g[gi].group,\n'
    '                      efs_kv_get(h->kv, k_, sizeof(k_), v_, &n_) ? 0ULL : (unsigned long long)rd64be(v_),\n'
    '                      (unsigned long long)efs_raft_snap_index(h->g[gi].r)); }\n')
if len(sys.argv) > 2:  # start line only (any commit)
    open(p, 'w').write(s)
    sys.exit()
put('static void host_publish_cursor(struct efs_raft_host *h,const uint64_t *cursor,int kv_rc)\n{',
    r'''/* K563 probe. [0] follower, [1] leader */
static unsigned long long k563_n[2], k563_bad[2], k563_pub[2], k563_pub_bad[2], k563_ahead[2];
static void k563_look(struct efs_raft_host *h, int gi, int publish)
{
    struct efs_raft *r = h->g[gi].r;
    if (!h->disk || !h->g[gi].hosted || !r) return;
    uint64_t cursor = __atomic_load_n(&h->g[gi].cursor_durable, __ATOMIC_ACQUIRE);
    uint64_t covered = efs_raft_disk_covered_index(h->disk, h->g[gi].group, efs_raft_disk_synced_bytes(h->disk));
    if (!cursor || !covered) return;
    int lead = efs_raft_role(r) == EFS_RAFT_LEADER, bad = cursor > covered;
    __atomic_fetch_add(publish ? &k563_pub[lead] : &k563_n[lead], 1, __ATOMIC_RELAXED);
    if (bad) __atomic_fetch_add(publish ? &k563_pub_bad[lead] : &k563_bad[lead], 1, __ATOMIC_RELAXED);
    if (bad && cursor - covered > k563_ahead[lead]) k563_ahead[lead] = cursor - covered;
}
static void *k563_sample(void *arg)
{
    struct efs_raft_host *h = arg;
    for (unsigned i = 1;; i++) {
        usleep(200);
        for (int g = 0; g < HOST_NGROUPS; g++) k563_look(h, g, 0);
        if (i % 2000 == 0)
            for (int l = 0; l < 2; l++)
                fprintf(stderr, "K563PROBE %s samples=%llu above=%llu publishes=%llu above=%llu most_ahead=%llu\n",
                        l ? "leader" : "follower", k563_n[l], k563_bad[l], k563_pub[l], k563_pub_bad[l], k563_ahead[l]);
    }
    return NULL;
}
''')
put('    for(int i=0;i<HOST_NGROUPS;i++)\n        __atomic_store_n(&h->g[i].cursor_durable,cursor[i],__ATOMIC_RELEASE);\n}',
    '')
tail = '        __atomic_store_n(&h->g[i].cursor_durable,cursor[i],__ATOMIC_RELEASE);\n'
assert s.count(tail) == 1
s = s.replace(tail, tail + '''    static int started;
    if (!__atomic_exchange_n(&started, 1, __ATOMIC_ACQ_REL)) {
        pthread_t t;
        if (pthread_create(&t, NULL, k563_sample, h)) abort();
    }
    for (int i = 0; i < HOST_NGROUPS; i++) k563_look(h, i, 1);
''')
open(p, 'w').write(s)
