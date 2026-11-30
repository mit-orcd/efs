#!/usr/bin/env python3
"""K209 evidence only, never merged: count at apply what the member logs of a stress run cannot show.

restage_hooks.py TREE, after scripts/evidence/k208/refuse_hooks.py TREE (it uses that script's event ring), then build tests/faults/efsd.
Every edit anchors on exact text and fails if the anchor is not there exactly once. A member writes to stderr:
  k209ev late-prepare      a chunk PREPARE applied after this member applied RESOLVE COMMIT of the same txid and shard
                           (looked for in the last 16,384 events)
  k209ev restaged          such a PREPARE wrote a stage; `ticket=` the record's PUT ticket state at that moment
  k209ev retired-over-stage-commit|abort|unread  TXN_RETIRE applied while a stage of the txid stood on the coordinator
                           shard; the word is the retired decision
Every member of a group applies the same log, so each event is printed once per member.
"""
import sys
from pathlib import Path

FIND = r"""/* K209 evidence only: never merged */
static int k209_resolved(const struct efs_txid *t, uint32_t shard)
{
    int hit = 0;
    pthread_mutex_lock(&k208mu);
    for (unsigned n = k208n, back = 0; n && back < 16384u && !hit; n--, back++) {
        const struct k208ev *e = &k208ring[(n - 1) % K208_RING];
        hit = e->what == 'V' && (e->ci & EFS_KV_SHARD_MASK) == shard && e->epoch / 1000u == EFS_TXN_COMMIT &&
              !memcmp(e->tx, t->bytes, EFS_TXN_ID_LEN);
    }
    pthread_mutex_unlock(&k208mu);
    return hit;
}
"""


def edit(path, pairs):
    text = path.read_text()
    for old, new in pairs:
        assert text.count(old) == 1, (path.name, old, text.count(old))
        text = text.replace(old, new)
    path.write_text(text)


path = Path(sys.argv[1]) / 'src/meta/meta_apply/pub_stage.c'
anchor = "        return EFS_ERR_INVAL; /* never stage under another chunk's key */\n"
staged = "    k208ev_put('S', p.ino, p.chunk_index, p.content_epoch, t);\n"
retire = "    k208ev_put('R', 0, coord_shard, 0, t);\n    a->t = *t;\n"
edit(path, [
    ('static void k208ev_dump(void)\n{', FIND + 'static void k208ev_dump(void)\n{'),
    (anchor, anchor + """    int k209late = k209_resolved(t, shard);
    if (k209late)
        fprintf(stderr, "k209ev late-prepare ino=%llu ci=%u\\n", (unsigned long long)p.ino, p.chunk_index);
"""),
    (staged, staged + """    if (k209late) {
        struct efs_put_ticket k209tk;
        uint32_t k209st = 0;
        if (efs_put_ticket_from_pub(&p, &k209tk) == EFS_OK)
            (void)efs_put_ticket_state(kv, &k209tk, &k209st);
        fprintf(stderr, "k209ev restaged ino=%llu ci=%u ticket=%u\\n", (unsigned long long)p.ino, p.chunk_index,
                k209st);
    }
"""),
    (retire, retire + """    if (pub_stage_scan(kv, coord_shard & EFS_KV_SHARD_MASK, a) == EFS_OK && a->n) {
        int k209d = EFS_TXN_UNDECIDED;
        int k209rc = efs_txn_decision_get(kv, coord_shard, t, &k209d);
        fprintf(stderr, "k209ev retired-over-stage-%s n=%u\\n",
                k209rc != EFS_OK ? "unread" : k209d == EFS_TXN_COMMIT ? "commit" : "abort", a->n);
    }
    memset(a, 0, sizeof(*a));
    a->t = *t;
"""),
])
print('hooked', path)
