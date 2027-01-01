"""Measure owner proofs inside admission on disposable sources only.

The TLS helpers sub_session(), sub_now() and sub_add(slot,value) belong to
the enclosing submit probe. Owner includes the local read index and lookup,
or a remote owner query. The ReadIndex subtotal includes start, lock and all
sleep slices. These slices partition time inside host_waiter_sleep, including
entry and exit bookkeeping. Cut a slice at the first eligible view observed
by host_read_floor_ready, whether in the caller or by the wake scanner with
cv_mu held. The sleeper copies its private floor into the waiter under cv_mu
and back before releasing cv_mu. No clock subtraction across machines.

0..8 owner_ns, ri_ns, session_get_ns, owner_remote_ns, ri_start_ns,
     ri_lock_ns, ri_queue_sleep_ns, ri_quorum_sleep_ns, ri_apply_sleep_ns
9..15 owner_calls, ri_calls, session_get_calls, owner_remote_calls,
     ri_sleeps, ri_ready_sleep_ns, ri_apply_sleeps

Queue lasts until requested round visible. Quorum lasts until eligible
proof index captured. Apply lasts until that index is visibly applied.
Ready lasts from that observation through returning from sleep. A transition
missed between scans is charged to the prior state until first observed.
A timeout with no such observation charges the remaining wait to the last
observed state. No timing field is used to control a read decision.
"""
from pathlib import Path


def add_read_probe():
    if Path('.git').exists():
        raise RuntimeError('Use an unpacked source tree')
    edits = {}

    def replace(name, old, new, region=None):
        path = Path('src/server') / name
        text = edits.get(path, path.read_text())
        lo, hi = (0, len(text))
        if region:
            lo = text.index(region)
            hi = text.index('\n}', lo)
        section = text[lo:hi]
        if section.count(old) != 1:
            raise ValueError((name, region, old[:64]))
        edits[path] = text[:lo] + section.replace(old, new) + text[hi:]

    # Callbacks installed once before any threads exist.
    replace('read_proof.h', '    uint64_t pair_parallel, pair_scalar;', '''    uint64_t pair_parallel, pair_scalar;
    int (*probe_active)(void);
    void (*probe_add)(unsigned, uint64_t);
    uint64_t (*probe_clock)(void);''')
    anchor = 'static int host_session_get_covered('
    replace('raft_host.c', anchor, '''__attribute__((constructor)) static void sub_read_init(void)
{
    g_read_proof_prof.probe_active = sub_session;
    g_read_proof_prof.probe_add = sub_add;
    g_read_proof_prof.probe_clock = sub_now;
}

''' + anchor)

    def wrap(region, statement, timer, count):
        mark = 'probe_t' + str(timer)
        replacement = f'''uint64_t {mark} = sub_session() ? sub_now() : 0;
    {statement}
    if ({mark}) {{
        sub_add({timer}, sub_now() - {mark});
        sub_add({count}, 1);
    }}'''
        replace('raft_host.c', statement, replacement, region)

    wrap('static int host_session_establish_admit_covered(',
         'int rc=host_session_owner_get(h,owner,query,sizeof(query),hint,&salt,covered);', 0, 9)
    wrap(anchor, 'rc = (covered&(1u<<group)) ? EFS_OK : host_read_index(h, group, hint);', 1, 10)
    wrap(anchor, 'rc = efs_session_get(h->kv, uuid, &rec);', 2, 11)
    wrap('static int host_session_owner_get(',
         'int rc=host_ask_leader(h,owner,query,len,&reply);', 3, 12)

    # Only in-process sleeper fields. All condition checks remain unmodified.
    replace('group_view.h', 'struct host_read_floor {uint64_t index,context;};',
            '''struct host_read_floor {
    uint64_t index,context;
    uint64_t probe_round, probe_proof, probe_ready;
    int probe_enabled;
};''')
    check = '    if (floor->index)\n        return !v->has'
    replace('group_view_impl.h', check, '''    if (floor->probe_enabled) {
        int started = !floor->probe_round && v->read_round >= round;
        int proven = !floor->probe_proof && floor->index;
        int ready = !floor->probe_ready && floor->index && v->applied >= floor->index;
        if (started || proven || ready) {
            struct timespec probe_ts;
            clock_gettime(CLOCK_MONOTONIC, &probe_ts);
            uint64_t now = (uint64_t)probe_ts.tv_sec * 1000000000ull + probe_ts.tv_nsec;
            if (started) floor->probe_round = now;
            if (proven) floor->probe_proof = now;
            if (ready) floor->probe_ready = now;
        }
    }
''' + check)

    def proof(old, new):
        replace('read_proof.c', old, new, 'static int host_read_index_admitted(')

    point = 'static int host_read_index_admitted('
    replace('read_proof.c', point, '''static uint64_t sub_read_clip(uint64_t t, uint64_t start, uint64_t end)
{
    if (!t || t >= end) return end;
    return t < start ? start : t;
}

''' + point)
    init = '    struct host_read_floor floor={0};'
    proof(init, init + '''
    struct read_proof_prof *sub_prof = &g_read_proof_prof;
    floor.probe_enabled = sub_prof->probe_active && sub_prof->probe_active();
    uint64_t probe_start = 0;''')
    start = '            host_read_request(rp,group,round);'
    proof(start, '''            if (floor.probe_enabled) probe_start = sub_prof->probe_clock();
''' + start + '''
            if (floor.probe_enabled) sub_prof->probe_add(4, sub_prof->probe_clock() - probe_start);''')
    proof('''        if (round_idle && !first)
            read_proof_host_start(rp->rp_host);''', '''        if (round_idle && !first) {
            if (floor.probe_enabled) probe_start = sub_prof->probe_clock();
            read_proof_host_start(rp->rp_host);
            if (floor.probe_enabled) sub_prof->probe_add(4, sub_prof->probe_clock() - probe_start);
        }''')
    lock = '        group_view_wait_lock(rp->rp_gv);'
    proof(lock, '''        if (floor.probe_enabled) probe_start = sub_prof->probe_clock();
''' + lock + '''
        if (floor.probe_enabled) sub_prof->probe_add(5, sub_prof->probe_clock() - probe_start);''')
    call = '''            host_waiter_sleep(rp->rp_gv, group, 3, want, v.stamp, until,
                              round, admitted_term, proof_only, &floor);'''
    proof(call, '''            if (floor.probe_enabled) probe_start = sub_prof->probe_clock();
''' + call + '''
            if (floor.probe_enabled) {
                uint64_t stop = sub_prof->probe_clock();
                uint64_t ready = sub_read_clip(floor.probe_ready, probe_start, stop);
                uint64_t proven = sub_read_clip(floor.probe_proof, probe_start, ready);
                uint64_t started = sub_read_clip(floor.probe_round, probe_start, proven);
                sub_prof->probe_add(6, started - probe_start);
                sub_prof->probe_add(7, proven - started);
                sub_prof->probe_add(8, ready - proven);
                sub_prof->probe_add(13, 1);
                sub_prof->probe_add(14, stop - ready);
                sub_prof->probe_add(15, ready > proven);
            }''')
    for path, body in edits.items():
        path.write_text(body)


add_read_probe()
