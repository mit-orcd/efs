#!/usr/bin/env python3
"""K204 evidence only, never merged: why a decided transaction's TXN_RETIRE lags.

fin_hooks.py TREE, after trunc_hooks.py TREE, then build tests/faults/efsd. Every edit anchors on exact text and fails
unless it is there once. Lines go to stderr with fprintf, not the telemetry queue (which drops records under load), and
carry their own clock (t=, epoch seconds):
  k204fin decided  the DECIDE answered: rc, and the transaction id's age (a publication id's age starts at the mount)
  k204fin item     one finisher item, when it ends: kind (host_fin_add's retire_only: 0 read the decision, 1 retire
                   only, 2 abort), items left queued when it was taken, time queued, time worked, polls in its three
                   retry loops, the last RESOLVE rc, and whether the finisher counted it done or dropped
  k204fin retire   one TXN_RETIRE proposal: who (fin, recover, shrink, sweep), leader here or forwarded, rc, time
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
s = edit(s, '''    pack_retire(cmd, t, coord);
    rc = host_bg_propose(h, efs_raft_shard_group(coord), cmd, HOST_RETIRE_LEN, 0);
''', '''    pack_retire(cmd, t, coord);
    int k204l = host_leads(h, efs_raft_shard_group(coord));
    uint64_t k204s = now_ns();
    rc = host_bg_propose(h, efs_raft_shard_group(coord), cmd, HOST_RETIRE_LEN, 0);
    uint64_t k204e = now_ns();
    fprintf(stderr, "k204fin retire t=%.6f tx=%016llx%016llx who=%s lead=%d rc=%d us=%llu\\n", (double)k204e / 1e9,
            K204_T(t), k204who, k204l, rc, (unsigned long long)((k204e - k204s) / 1000));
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
s = edit(s, '''        h->fin_n--;
        pthread_mutex_unlock(&h->fin_mu);
        host_fin_one(h, &it);
''', '''        h->fin_n--;
        int k204q = (int)h->fin_n;
        pthread_mutex_unlock(&h->fin_mu);
        uint64_t k204s = now_ns();
        uint64_t k204done = __atomic_load_n(&h->fin_done, __ATOMIC_RELAXED);
        uint64_t k204drop = __atomic_load_n(&h->fin_dropped, __ATOMIC_RELAXED);
        k204who = "fin";
        k204p_dec = k204p_ab = k204p_res = 0;
        k204rrc = 0;
        host_fin_one(h, &it);
        uint64_t k204e = now_ns();
        fprintf(stderr, "k204fin item t=%.6f tx=%016llx%016llx kind=%d qlen=%d qwait_us=%llu run_us=%llu "
                "polls=%u,%u,%u rrc=%d done=%d drop=%d\\n", (double)k204e / 1e9, K204_T(&it.t), (int)it.retire_only,
                k204q, (unsigned long long)((k204s - it.born_ns) / 1000), (unsigned long long)((k204e - k204s) / 1000),
                k204p_dec, k204p_ab, k204p_res, k204rrc,
                (int)(__atomic_load_n(&h->fin_done, __ATOMIC_RELAXED) - k204done),
                (int)(__atomic_load_n(&h->fin_dropped, __ATOMIC_RELAXED) - k204drop));
''')
s = edit(s, 'host_txn_retire(h, &rec->t, coord);', '(k204who = "recover", host_txn_retire(h, &rec->t, coord));')
s = edit(s, 'host_txn_retire(h, t, coord);', '(k204who = stop ? "shrink" : "sweep", host_txn_retire(h, t, coord));')
path.write_text(s)
print('fin hooks', path)
