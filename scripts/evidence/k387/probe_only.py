#!/usr/bin/env python3
"""K387 proof 1 (scratch, never for merge): probe a kept connection before a member is marked down.

Applies to src/client/node_cache.c of the tree it is run from. Adds only the probe half of the design:
one probe connection per member, outside the pool, HEARTBEAT on it before each of the four marking
paths and in node_probe_run. No kept request connection, no failed_out=3, no mount refusal. Lines:
`k387-mark path=P probe=no-answer|no-conn` (every mark), `k387-kept path=P` (first 100 per mount),
`k387-open node=N ok=0|1`. Fails if an anchor is not found exactly once."""
from pathlib import Path

p = Path('src/client/node_cache.c')
s = p.read_text()


def rep(old, new):
    global s
    assert s.count(old) == 1, (s.count(old), old)
    s = s.replace(old, new)


HELPERS = r'''static void node_probe_maybe_start(int idx, int64_t now);

/* K387 scratch: the probe connections. */
static struct efs_conn *kp[EFS_MAX_NODES];
static int kp_head[EFS_MAX_NODES], kp_tail[EFS_MAX_NODES], kp_tried[EFS_MAX_NODES];
static pthread_mutex_t kp_mu[EFS_MAX_NODES] = {[0 ... EFS_MAX_NODES - 1] = PTHREAD_MUTEX_INITIALIZER};

/* Heartbeats sent and not yet answered, oldest first: ACKs come back in order, so each ACK names its send
 * time. A thread's verdict counts only a heartbeat sent at or after its own ask. */
#define KP_RING 64
static int64_t kp_sent[EFS_MAX_NODES][KP_RING], kp_acked[EFS_MAX_NODES];
static __thread int64_t kp_since;

static void kp_drop(int idx)
{
    if (kp[idx])
        efs_conn_destroy(kp[idx]);
    kp[idx] = NULL;
    kp_head[idx] = kp_tail[idx] = 0;
}

static void kp_open(int idx)
{
    pthread_mutex_lock(&kp_mu[idx]);
    if (!kp[idx]) {
        uint64_t previous = efs_client_rpc_deadline_ms();
        efs_client_rpc_set_deadline_ms((uint64_t)monotonic_ms() + 5000);
        int fd = efs_connect_tcp(g_client.nodes[idx].addr, g_client.nodes[idx].port);
        struct efs_conn *c = fd >= 0 ? efs_conn_wrap_tcp(fd, 0) : NULL;
        if (fd >= 0 && !c)
            close(fd);
        if (c) {
            efs_set_recv_timeout(fd, EFS_IO_TIMEOUT_MS);
            efs_set_send_timeout(fd, EFS_IO_TIMEOUT_MS);
            if (efs_conn_declare(c) != EFS_OK) {
                efs_conn_destroy(c);
                c = NULL;
            }
        }
        kp[idx] = c;
        kp_head[idx] = kp_tail[idx] = 0;
        efs_client_rpc_set_deadline_ms(previous);
        fprintf(stderr, "k387-open node=%u ok=%d\n", (unsigned)g_client.nodes[idx].id, c != NULL);
    }
    pthread_mutex_unlock(&kp_mu[idx]);
}

/* The probe's own I/O bound: a caller's expired deadline must not fail a read and drop a healthy connection. */
static uint64_t kp_bound(void)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms((uint64_t)monotonic_ms() + 1000);
    return previous;
}

/* kp_mu held: read every ACK there is; wait up to wait_ms for the first. */
static void kp_drain(int idx, int wait_ms)
{
    while (kp[idx] && kp_head[idx] != kp_tail[idx]) {
        struct pollfd p = {.fd = kp[idx]->fd, .events = POLLIN};
        if (poll(&p, 1, wait_ms) <= 0)
            return;
        wait_ms = 0;
        uint8_t type = 0;
        void *reply = NULL;
        uint32_t len = 0;
        uint64_t previous = kp_bound();
        int ok = efs_conn_recv_msg(kp[idx], &type, &reply, &len) == 0 && type == EFS_MSG_HEARTBEAT_ACK;
        efs_client_rpc_set_deadline_ms(previous);
        free(reply);
        if (!ok) {
            fprintf(stderr, "k387-lost node=%u why=recv type=%u\n", (unsigned)g_client.nodes[idx].id, type);
            kp_drop(idx);
            return;
        }
        kp_acked[idx] = kp_sent[idx][kp_head[idx]++ % KP_RING];
    }
}

static void kp_ask(int idx)
{
    pthread_mutex_lock(&kp_mu[idx]);
    kp_drain(idx, 0);
    kp_since = monotonic_ms();
    if (kp[idx] && kp_tail[idx] - kp_head[idx] < KP_RING) {
        uint64_t previous = kp_bound();
        int rc = efs_conn_send_msg(kp[idx], EFS_MSG_HEARTBEAT, NULL, 0);
        efs_client_rpc_set_deadline_ms(previous);
        if (rc != 0) {
            fprintf(stderr, "k387-lost node=%u why=send\n", (unsigned)g_client.nodes[idx].id);
            kp_drop(idx);
        } else {
            kp_sent[idx][kp_tail[idx]++ % KP_RING] = kp_since;
        }
    }
    pthread_mutex_unlock(&kp_mu[idx]);
}

/* 1 answered, 0 not, -1 no probe connection. */
static int kp_collect(int idx, int wait_ms)
{
    int64_t end = monotonic_ms() + (wait_ms < 0 ? 0 : wait_ms);
    pthread_mutex_lock(&kp_mu[idx]);
    kp_drain(idx, 0);
    while (kp[idx] && kp_acked[idx] < kp_since && kp_head[idx] != kp_tail[idx]) {
        int64_t left = end - monotonic_ms();
        if (left <= 0)
            break;
        kp_drain(idx, (int)left);
    }
    int r = kp_acked[idx] >= kp_since ? 1 : kp[idx] ? 0 : -1;
    if (r == 1)
        __atomic_store_n(&g_client.node_reply_ms[idx], monotonic_ms(), __ATOMIC_RELAXED);
    pthread_mutex_unlock(&kp_mu[idx]);
    return r;
}

static void kp_said(const char *path, int idx, int r)
{
    static int kept;
    if (r == 1) {
        if (__sync_fetch_and_add(&kept, 1) < 100)
            fprintf(stderr, "k387-kept path=%s node=%u\n", path, (unsigned)g_client.nodes[idx].id);
    } else {
        fprintf(stderr, "k387-mark path=%s node=%u probe=%s\n", path, (unsigned)g_client.nodes[idx].id, r < 0 ? "no-conn" : "no-answer");
    }
}
'''
rep('static void node_probe_maybe_start(int idx, int64_t now);\n\n/* K106: members whose',
    HELPERS + '\n/* K106: members whose')

# Every member gets its probe connection at the mount's first checkout; a lost one is reopened after a later dial
# succeeds, never from a failing checkout (a capped member would cost each one the whole bound).
rep('''            /* busy already set */
            pthread_mutex_unlock(&g_client.conn_lock[idx]);
            return nc;''', '''            /* busy already set */
            pthread_mutex_unlock(&g_client.conn_lock[idx]);
            if (!__atomic_load_n(&kp[idx], __ATOMIC_RELAXED))
                kp_open(idx);
            return nc;''')
rep('''    int n = pool_size();

    int64_t admission_end = monotonic_ms() + EFS_NODE_ADMISSION_MS;''',
    '''    int n = pool_size();
    for (uint32_t i = 0, have = __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE); i < have; i++)
        if (!__sync_fetch_and_or(&kp_tried[i], 1))
            kp_open((int)i);

    int64_t admission_end = monotonic_ms() + EFS_NODE_ADMISSION_MS;''')

# Paths 1 (dial silent) and 3 (fourth failed dial).
rep('''            int64_t dial_from = monotonic_ms();
''', '''            int64_t dial_from = monotonic_ms();
            kp_ask(idx);
''')
rep('''            if (!nc) {
                pthread_mutex_lock(&g_client.conn_lock[idx]);''', '''            if (!nc) {
                int alive = -1;
                if (!local_failure && !redial) {
                    if (!silent)
                        kp_ask(idx);
                    int64_t left = admission_end - monotonic_ms();
                    alive = kp_collect(idx, silent || left < 0 ? 0 : (int)left);
                }
                pthread_mutex_lock(&g_client.conn_lock[idx]);''')
rep('''                if (silent) {
                    g_client.node_mute[idx] = 1;''', '''                if (silent && alive != 1) {
                    g_client.node_mute[idx] = 1;''')
rep('''                if (silent && !redial && NODE_ANSWERED_SINCE(idx, dial_from)) {
                    g_client.node_noaccept[idx] = 1; /* K106: no mark and no count */
                } else if (whole) {
                    newly = node_mark_silent_locked(idx, now, &dials, &waits); /* K106: one is enough, as for a waiter */''',
    '''                if (alive == 1) {
                    g_client.node_noaccept[idx] = 1;
                    g_client.node_fail_streak[idx] = 0;
                    kp_said(silent ? "dial-silent" : "dial-failed", idx, 1);
                } else if (silent && !redial && NODE_ANSWERED_SINCE(idx, dial_from)) {
                    g_client.node_noaccept[idx] = 1; /* K106: no mark and no count */
                } else if (whole) {
                    newly = node_mark_silent_locked(idx, now, &dials, &waits); /* K106: one is enough, as for a waiter */
                    if (newly)
                        kp_said("dial-silent", idx, alive);''')
rep('''                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
                        /* K106: marked by silence''', '''                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
                        kp_said("dial-streak", idx, alive);
                        /* K106: marked by silence''')
# An answered member with a held connection: go on waiting for it under the same deadline.
rep('''                pthread_cond_signal(&g_client.conn_cv[idx]);
                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                if (newly || waits)''', '''                pthread_cond_signal(&g_client.conn_cv[idx]);
                if (alive == 1 && now < admission_end) {
                    int held = 0;
                    for (int s = 0; s < n; s++)
                        held |= g_client.conn[idx][s] != NULL;
                    if (held)
                        continue; /* conn_lock held, as at the loop's head */
                }
                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                if (newly || waits)''')

# Path 2: the reply waiter's exchange.
rep('''                int64_t asked = monotonic_ms();
                int verdict = node_exchange(host, port, idx, 0);''', '''                int64_t asked = monotonic_ms();
                kp_ask(idx);
                int verdict = node_exchange(host, port, idx, 0);
                int alive = verdict == NODE_EX_SILENT ? kp_collect(idx, 0) : -1;''')
rep('''                } else if (verdict == NODE_EX_SILENT) {
                    (void)node_mark_silent_locked(idx, now, &dials, &cut);''', '''                    if (alive == 1)
                        kp_said("waiter", idx, 1);
                } else if (verdict == NODE_EX_SILENT) {
                    if (node_mark_silent_locked(idx, now, &dials, &cut))
                        kp_said("waiter", idx, alive);''')

# The background probe holding a mark.
rep('''        int verdict = node_exchange(p->host, p->port, p->idx, 1);
        pthread_mutex_lock(&g_client.conn_lock[p->idx]);''', '''        kp_ask(p->idx);
        int verdict = node_exchange(p->host, p->port, p->idx, 1);
        int alive = verdict == NODE_EX_SILENT ? kp_collect(p->idx, 0) : -1;
        pthread_mutex_lock(&g_client.conn_lock[p->idx]);
        if (alive == 1) {
            g_client.node_down_until_ms[p->idx] = 0;
            g_client.node_fail_streak[p->idx] = 0;
            g_client.node_mute[p->idx] = 0;
            g_client.node_noaccept[p->idx] = 1;
            kp_said("bg-probe", p->idx, 1);
            break;
        }''')

# Path 4: note_fail at the fourth failure.
rep('''    pthread_mutex_lock(&g_client.conn_lock[idx]);
    now = monotonic_ms();
    if (deadline && now >= (int64_t)deadline) {''', '''    pthread_mutex_lock(&g_client.conn_lock[idx]);
    int ask = g_client.node_down_until_ms[idx] <= monotonic_ms() &&
              g_client.node_fail_streak[idx] + 1 >= EFS_NODE_DOWN_FAILS;
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    int alive = -1;
    if (ask) {
        kp_ask(idx);
        int64_t left = deadline ? (int64_t)deadline - monotonic_ms() : EFS_NODE_ADMISSION_MS;
        alive = kp_collect(idx, left > EFS_NODE_ADMISSION_MS ? EFS_NODE_ADMISSION_MS : (int)left);
    }
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    now = monotonic_ms();
    if (alive == 1) {
        g_client.node_noaccept[idx] = 1;
        g_client.node_fail_streak[idx] = 0;
        pthread_mutex_unlock(&g_client.conn_lock[idx]);
        kp_said("note-fail", idx, 1);
        return;
    }
    if (deadline && now >= (int64_t)deadline) {''')
rep('''    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS)
        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
    pthread_mutex_unlock''', '''    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS) {
        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
        kp_said("note-fail", idx, alive);
    }
    pthread_mutex_unlock''')
# helpers must precede note_fail: move them above it
start = s.index('static void node_probe_maybe_start(int idx, int64_t now);\n\n/* K387 scratch')
end = s.index('\n/* K106: members whose', start)
block = s[start:end]
s = s[:start] + s[end:]
i = s.index('void efs_client_node_note_reply(efs_node_id_t node_id)')
s = s[:i] + block + '\n' + s[i:]
p.write_text(s)
print('k387 probe-only patch applied')
