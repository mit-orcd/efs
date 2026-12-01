#!/usr/bin/env python3
"""K190 truncate series: make an unpacked tree's EFS_FAULTS daemon say when an apply refuses a publication.

epoch_refusal_log.py TREE    edits TREE/src/server/raft_host.c; release builds are unchanged (EFS_FAULTS only)

"evidence: report-apply refused why=N" for a record of a REPORT batch (1 row epoch, 3 lane epoch: a truncate came
between the pack and the apply; other N are ordinary contention), "evidence: prepare refused kind=N" for a PREPARE
answered EFS_ERR_STALE (a unit's pin of an old epoch among them). Devel logs neither.
"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/server/raft_host.c'
s = p.read_text()


def after(anchor, lines):
    global s
    assert s.count(anchor) == 1, anchor
    s = s.replace(anchor, anchor + '#if EFS_FAULTS\n' + lines + '#endif\n')


after("""                     efs_meta_apply_publish(h->kv, &p);
        /* A deleted file settles its ticket (GONE) before this point; any
         * remaining NOT_FOUND is the same historical no-op. */
""", """        if (rc == EFS_ERR_STALE)
            fprintf(stderr, "evidence: report-apply refused why=%d ino=%llu ci=%u\\n",
                    efs_meta_apply_publish_stale_why(), (unsigned long long)p.ino, p.chunk_index);
""")
after("""        rc = efs_txn_apply_prepare(h->kv, c.kind, &c.t, &c.p, c.key, c.klen, c.pay,
                                   c.plen);
""", """        if (rc == EFS_ERR_STALE)
            fprintf(stderr, "evidence: prepare refused kind=%d\\n", c.kind);
""")
p.write_text(s)
print('epoch refusal log added to', p)
