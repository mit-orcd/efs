"""K395 diagnostic only, never committed into the product: `python3 stuck.py TREE` on a TREE of claude/k393-k342-diag
(fe66bf76a, its call-end and wait-over lines) with devel's test_k106_accept_starved.py adds:
- `k395wait:` lines once a FUSE call is 30 s old: every new wait (`new`) and every restart of a wait's clock (`reset`),
  with the code that did it (`by`: who stamped the record's last event; `at`: who moved or began the wait), both as
  offsets from efs_wait_begin (address = `nm efs-fuse` of efs_wait_begin + offset, then addr2line);
- `k395busy:` a line per BUSY inode reply (at most 30000): the member that answered, the mount's noted leader of each
  group (for what keeps a mount on one member);
- in the test, a call still not returned 100 s after the writers are told to stop: the call is printed (`k395stuck:`).
  Take stacks or member status by hand while the test waits: `gdb -p <efs-fuse pid> -batch -ex 'thread apply all bt'`,
  `efs-mgmt raft-status 127.0.0.1:<port>` (member n is at the run's first port + n - 1).
`by` covers only the two event entry points patched below. The patch shifts the line numbers of inode_rpc.c, progress.c
and ll_run.c.
It also adds `k395ask:` in raft_host.c (a member's failed request for a group it does not host: whom it asked, the
skipped member, the remembered leader, the heartbeat marks; at most 4,000 lines a process) and, in the test, `k395open:`
(for each failed open(), after the flags clear, what stat() of the name says through a fresh mount). Round one of Dec 14
ran an earlier version that read raft-status from inside the test, which hangs.
The outside watcher, while a copy's log shows `k395stuck:` (i = the copy, port of member m = 19000 + i*200 + m - 1):
    for m in 1 4; do timeout 20 ./efs-mgmt raft-status 127.0.0.1:$((19000+i*200+m-1)); done   # twice, 20 s apart

The member-side trace of the page: `timeout -s INT 12 gdb -p <member 1 efsd pid> -batch -nx -x bp.gdb`, with bp.gdb:
    set pagination off
    break host_rpc_submit
    commands
     silent
     printf "submit rid=%d group=%d cmd=%d/%d io_ms=%d\\n", rid, group, cmd[0], cmd[1], io_ms
     continue
    end
    continue
    detach
(rid is the raft id: member number minus 1.)"""
import os, sys
os.chdir(sys.argv[1])


def edit(path, a, b, n=1):
    s = open(path).read()
    assert s.count(a) == n, (path, a[:60], s.count(a))
    open(path, 'w').write(s.replace(a, b))


edit('src/client/progress.h', '    const char *diag_why;', '    void *diag_by;\n    const char *diag_why;')
p = 'src/client/progress.c'
edit(p, 'static void stamp(struct efs_progress *rec, uint64_t at)\n{\n',
     '''__thread uint64_t efs_diag_call_t0; /* set by ll_run.c at each FUSE call */

static void diag_wait(const char *what, const struct efs_wait *w, void *by, void *at)
{
    static unsigned told;
    const uint64_t now = efs_wait_now_ms();
    if (!efs_diag_call_t0 || now - efs_diag_call_t0 < 30000 || __atomic_fetch_add(&told, 1, __ATOMIC_RELAXED) >= 20000)
        return;
    fprintf(stderr, "k395wait: %s call_age=%llu wait_age=%llu by=%ld at=%ld\\n", what,
            (unsigned long long)(now - efs_diag_call_t0), (unsigned long long)(w->since_ms ? now - w->since_ms : 0),
            by ? (long)((char *)by - (char *)efs_wait_begin) : 0, (long)((char *)at - (char *)efs_wait_begin));
}

static void stamp(struct efs_progress *rec, uint64_t at)
{
''')
edit(p, '    w->since_ms = w->from_ms = efs_wait_now_ms();\n',
     '    w->since_ms = w->from_ms = efs_wait_now_ms();\n    diag_wait("new", w, NULL, __builtin_return_address(0));\n')
edit(p, 'void efs_wait_moved(struct efs_wait *w, uint64_t at_ms)\n{\n    if (at_ms > w->seen_ms) {\n',
     'void efs_wait_moved(struct efs_wait *w, uint64_t at_ms)\n{\n    if (at_ms > w->seen_ms) {\n        diag_wait("reset", w, t_scope ? t_scope->rec->diag_by : NULL, __builtin_return_address(0));\n')
# who stamped the record: the three public entry points of an event
s = open(p).read()
for a in ('        stamp(t_scope->rec, efs_wait_now_ms());\n', '        stamp(s->rec, efs_wait_now_ms());\n'):
    assert s.count(a) == 1, a
    rec = a.split('stamp(')[1].split(',')[0]
    s = s.replace(a, f'        {rec}->diag_by = __builtin_return_address(0),\n' + a)
open(p, 'w').write(s)
p = 'src/client/efs_fuse/ll_run.c'
edit(p, 'static __thread uint64_t ll_t0;', 'static __thread uint64_t ll_t0;\nextern __thread uint64_t efs_diag_call_t0;')
s = open(p).read()
assert s.count('    ll_t0 = stats_now_ms();\n') >= 10
open(p, 'w').write(s.replace('    ll_t0 = stats_now_ms();\n', '    ll_t0 = efs_diag_call_t0 = stats_now_ms();\n'))

p = 'src/client/inode_rpc.c'
edit(p, '        if (r->status == EFS_INODE_RPC_BUSY) {\n            saw_busy = 1;\n',
     '        if (r->status == EFS_INODE_RPC_BUSY) {\n            saw_busy = 1;\n'
     '            static unsigned told;\n'
     '            if (__atomic_fetch_add(&told, 1, __ATOMIC_RELAXED) < 30000)\n'
     '                fprintf(stderr, "k395busy: type=%u attempt=%d from=%u noted_g0=%u noted_g2=%u down=%d\\n", type, attempt,\n'
     '                        nid, rpc_leader_of(0), rpc_leader_of(2),\n'
     '                        efs_client_node_is_down(nid));\n', 2)
p = 'tests/test_k106_accept_starved.py'
edit(p, "        self.stop, self.ops, self.th = threading.Event(), [], []\n",
     "        self.stop, self.ops, self.th, self.cur = threading.Event(), [], [], {}\n")
edit(p, "                t0 = time.time()\n                try:\n                    if name == 'open':",
     "                t0 = time.time()\n                self.cur[t] = (name, t0, path)\n                try:\n                    if name == 'open':")
edit(p, "                    err = e.errno\n                self.ops.append(",
     "                    err = e.errno\n                self.cur.pop(t, None)\n                self.ops.append(")
edit(p, "        [t.join(120) for t in self.th]\n",
     """        [t.join(100) for t in self.th]
        if any(t.is_alive() for t in self.th):
            print(f'k395stuck: (call, age s, path) {[(n, round(time.time() - t0, 1), p) for n, t0, p in list(self.cur.values())]}', flush=True)
            # Nothing may start a process here: the child closes the inherited file descriptors on the mount, and that
            # close waits behind the stuck fsync. Read the members from outside (`efs-mgmt raft-status`).
            time.sleep(90)
            [t.join(20) for t in self.th]
""")

# Dec 14, second round: did the file of a failed open() exist, and who does a member ask for a group it does not host.
edit(p, "        self.stop, self.ops, self.th, self.cur = threading.Event(), [], [], {}\n",
     "        self.stop, self.ops, self.th, self.cur, self.bad = threading.Event(), [], [], {}, []\n")
edit(p, "                    err = e.errno\n                self.cur.pop(t, None)\n",
     "                    err = e.errno\n                    if name == 'open':\n"
     "                        self.bad.append((os.path.basename(path), err, round(time.time() - t0, 1), time.time()))\n"
     "                self.cur.pop(t, None)\n")
edit(p, "                wait(lambda: total(r'accept-starved: cleared') - c0 >= len(ids), 'the flags clearing', 10)\n",
     """                wait(lambda: total(r'accept-starved: cleared') - c0 >= len(ids), 'the flags clearing', 10)
                if wr and wr.bad:  # a fresh mount, so the answer is the servers'
                    time.sleep(20)
                    m2 = k.Mount(c, 1, f'chk-{time.time_ns()}')
                    for name, err, dur, t_end in list(wr.bad):
                        try:
                            st = os.stat(f'{m2.path}/{name}')
                            got = f'exists size={st.st_size}'
                        except OSError as e:
                            got = f'stat errno={e.errno}'
                        print(f'k395open: errno={err} dur_s={dur} checked_s_later={time.time() - t_end:.0f} {got} {name}', flush=True)
""")

p = 'src/server/raft_host.c'
edit(p, '        rc = host_rpc_submit(h, rid, group, cmd, clen, rep, io_ms);\n        if (rc != EFS_OK) {\n            /* K205',
     '''        rc = host_rpc_submit(h, rid, group, cmd, clen, rep, io_ms);
        if (!host_hosts(h, group) && (rc != EFS_OK || rep->rc != EFS_OK)) {
            static unsigned told;
            uint32_t mi, ma;
            host_peers_get(&h->gv, &mi, &ma);
            if (__atomic_fetch_add(&told, 1, __ATOMIC_RELAXED) < 4000)
                fprintf(stderr, "k395ask: group=%u cmd=%u/%u to=%d skip=%d noted=%d missed=%x marked=%x rc=%d reply_rc=%d hint=%d\\n",
                        group, cmd[0], clen > 1 ? cmd[1] : 0, rid, skip,
                        __atomic_load_n(&g_fwd_leader[group >> 1], __ATOMIC_RELAXED), mi, ma, rc,
                        rc == EFS_OK ? rep->rc : 0, rc == EFS_OK ? rep->leader_hint : -1);
        }
        if (rc != EFS_OK) {
            /* K205''')
