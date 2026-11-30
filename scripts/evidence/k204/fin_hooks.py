#!/usr/bin/env python3
"""K204 evidence only, never merged: why a decided transaction's TXN_RETIRE lags.

fin_hooks.py TREE, after trunc_hooks.py TREE, then build tests/faults/efsd. Every edit anchors on exact text and fails
unless it is there once. Lines go to stderr with fprintf, not the telemetry queue (which drops records under load), and
carry their own clock (t=, epoch seconds):
  k204fin decided  the DECIDE answered: rc, and the transaction id's age (a publication id's age starts at the mount)
  k204fin item     one finisher take, when its work ends: kind (host_fin_add's retire_only: 0 read the decision, 1
                   retire only, 2 abort), items queued when the thread came free (those it takes among them), how many
                   it took, the head item's time queued, time worked, polls in the three retry loops, the last RESOLVE
                   rc, and whether the finisher counted it done or dropped
  k204fin retire   one TXN_RETIRE of a proposal: group, retires in the proposal's entry, who (fin, recover, shrink,
                   sweep), leader here or forwarded, rc and time of the proposal
The tree may be one whose finisher proposes a TXN_RETIRE per item or one TXN_BATCH per group (K204's batch).
  k204fin full     the finisher's ring was full: the item is left to the recovery pass and the sweeper
The per-failed-call dump of trunc_hooks.py is switched off: its volume is what filled the log queue.
"""
import sys
from pathlib import Path


def edit(text, old, new):
    assert text.count(old) == 1, (old, text.count(old))
    return text.replace(old, new)


TOP = r"""/* K204 evidence only: never merged */
static __thread const char *k204who = "?";
static __thread unsigned k204p_dec, k204p_ab, k204p_res;
static __thread int k204rrc;
#define K204_T(t) (unsigned long long)rd64be((t)->bytes), (unsigned long long)rd64be((t)->bytes + 8)
static int host_leads(struct efs_raft_host *h, uint8_t group);

static void host_fin_add(struct efs_raft_host *h, const struct efs_txid *t,
"""

path = Path(sys.argv[1]) / 'src/server/raft_host.c'
s = path.read_text()
assert 'k204ev enter' in s, 'run trunc_hooks.py first'
s = edit(s, '        k204_left(h, ino);\n', '        (void)k204_left; /* fin_hooks: off */\n')
s = edit(s, 'static void host_fin_add(struct efs_raft_host *h, const struct efs_txid *t,\n', TOP)
s = edit(s, '''        __atomic_fetch_add(&h->fin_full, 1, __ATOMIC_RELAXED);
        pthread_mutex_unlock(&h->fin_mu);
        return;
''', '''        __atomic_fetch_add(&h->fin_full, 1, __ATOMIC_RELAXED);
        pthread_mutex_unlock(&h->fin_mu);
        fprintf(stderr, "k204fin full t=%.6f tx=%016llx%016llx kind=%d\\n", (double)now_ns() / 1e9, K204_T(t),
                retire_only);
        return;
''')
batched = 'static void host_retire_send(' in s
call = '    rc = host_bg_propose(h, group, cmd, clen, 0);\n' if batched else \
    '    rc = host_bg_propose(h, efs_raft_shard_group(coord), cmd, HOST_RETIRE_LEN, 0);\n'
if not batched:
    s = edit(s, '    pack_retire(cmd, t, coord);\n' + call, '''    pack_retire(cmd, t, coord);
    uint8_t group = efs_raft_shard_group(coord);
    uint32_t clen = HOST_RETIRE_LEN, n = 1;
''' + call)
s = edit(s, call, '''    int k204l = host_leads(h, group);
    uint64_t k204s = now_ns();
''' + call + '''    uint64_t k204e = now_ns();
    for (uint32_t k204i = 0; k204i < n; k204i++) {
        const uint8_t *k204c = n == 1 ? cmd : cmd + 6 + k204i * (2 + HOST_RETIRE_LEN);
        fprintf(stderr, "k204fin retire t=%.6f tx=%016llx%016llx g=%u n=%u who=%s lead=%d rc=%d us=%llu\\n",
                (double)k204e / 1e9, (unsigned long long)rd64be(k204c + 1), (unsigned long long)rd64be(k204c + 9),
                group, n, k204who, k204l, rc, (unsigned long long)((k204e - k204s) / 1000));
    }
    (void)clen;
''')
s = edit(s, '''    n = 0;
#if EFS_FAULTS
    if (rc == EFS_OK && dcmd)
''', '''    n = 0;
    fprintf(stderr, "k204fin decided t=%.6f tx=%016llx%016llx rc=%d idage_us=%lld\\n", (double)now_ns() / 1e9,
            K204_T(t), rc, (long long)(now_ns() - txid_ns(t)) / 1000);
#if EFS_FAULTS
    if (rc == EFS_OK && dcmd)
''')
if 'static uint64_t txid_ns(const struct efs_txid *t);' not in s:
    s = edit(s, 'static int host_leads(struct efs_raft_host *h, uint8_t group);\n',
             'static int host_leads(struct efs_raft_host *h, uint8_t group);\nstatic uint64_t txid_ns(const struct efs_txid *t);\n')
s = edit(s, '            usleep(4 * HOST_FIN_POLL_US);\n', '            k204p_ab++;\n            usleep(4 * HOST_FIN_POLL_US);\n')
s = edit(s, '        usleep(HOST_FIN_POLL_US);\n    }\n#if EFS_FAULTS\n',
         '        k204p_dec++;\n        usleep(HOST_FIN_POLL_US);\n    }\n#if EFS_FAULTS\n')
s = edit(s, '            usleep(HOST_FIN_POLL_US);\n        }\n    }\n    if (missed) {\n',
         '            k204p_res++;\n            usleep(HOST_FIN_POLL_US);\n        }\n    }\n    if (missed) {\n')
s = edit(s, 'rc = host_resolve_send(h, &it->t, sh, dec, &refused);',
         'rc = host_resolve_send(h, &it->t, sh, dec, &refused);\n            k204rrc = rc;')
BEFORE = '''        uint64_t k204s = now_ns();
        uint64_t k204done = __atomic_load_n(&h->fin_done, __ATOMIC_RELAXED);
        uint64_t k204drop = __atomic_load_n(&h->fin_dropped, __ATOMIC_RELAXED);
        k204who = "fin";
        k204p_dec = k204p_ab = k204p_res = 0;
        k204rrc = 0;
'''
AFTER = '''        uint64_t k204e = now_ns();
        fprintf(stderr, "k204fin item t=%.6f kind=%d qlen=%d took=%u qwait_us=%llu run_us=%llu "
                "polls=%u,%u,%u rrc=%d done=%d drop=%d\\n", (double)k204e / 1e9, k204kind, k204q, k204n,
                (unsigned long long)((k204s - k204born) / 1000), (unsigned long long)((k204e - k204s) / 1000),
                k204p_dec, k204p_ab, k204p_res, k204rrc,
                (int)(__atomic_load_n(&h->fin_done, __ATOMIC_RELAXED) - k204done),
                (int)(__atomic_load_n(&h->fin_dropped, __ATOMIC_RELAXED) - k204drop));
'''
HEAD = '''        int k204q = (int)h->fin_n, k204kind = (int)h->fin[h->fin_head].retire_only;
        uint64_t k204born = h->fin[h->fin_head].born_ns;
'''
if batched:
    old = '''        uint32_t n = host_fin_take(h, &it, r);
        pthread_mutex_unlock(&h->fin_mu);
        if (n)
            host_txn_retire_many(h, r, n);
        else
            host_fin_one(h, &it);
'''
    new = (HEAD + '''        uint32_t n = host_fin_take(h, &it, r);
        unsigned k204n = n ? n : 1;
        pthread_mutex_unlock(&h->fin_mu);
''' + BEFORE + '''        if (n)
            host_txn_retire_many(h, r, n);
        else
            host_fin_one(h, &it);
''' + AFTER)
else:
    old = '''        it = h->fin[h->fin_head];
        h->fin_head = (h->fin_head + 1) % HOST_FIN_MAX;
        h->fin_n--;
        pthread_mutex_unlock(&h->fin_mu);
        host_fin_one(h, &it);
'''
    new = (HEAD + '''        it = h->fin[h->fin_head];
        h->fin_head = (h->fin_head + 1) % HOST_FIN_MAX;
        h->fin_n--;
        unsigned k204n = 1;
        pthread_mutex_unlock(&h->fin_mu);
''' + BEFORE + '''        host_fin_one(h, &it);
''' + AFTER)
s = edit(s, old, new)
s = edit(s, 'host_txn_retire(h, &rec->t, coord);', '(k204who = "recover", host_txn_retire(h, &rec->t, coord));')
s = edit(s, 'host_txn_retire(h, t, coord);', '(k204who = stop ? "shrink" : "sweep", host_txn_retire(h, t, coord));')
path.write_text(s)
print('fin hooks', path)
