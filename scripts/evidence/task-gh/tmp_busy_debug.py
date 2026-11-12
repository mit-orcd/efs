#!/usr/bin/env python3
"""Task GH step 2: TEMPORARY debug prints for a host copy only (never committed to src/).
usage: tmp_busy_debug.py TREE   patches TREE/src/meta/meta_apply/append.c in place: one stderr line (prefix TMP-DBG) at
  - the foreign-OPEN scan callback (the row that makes a reserve BUSY: requester uuid, row uuid/epoch/seq/off/len),
  - both BUSY returns of append_reserve_inner (lane sequence moved; foreign OPEN), with line numbers of the copy,
  - the two places an OPEN reservation row becomes DONE (resolve; REPORT catch-up).
"""
import sys
p = sys.argv[1] + '/src/meta/meta_apply/append.c'
s = open(p).read()
def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)
sub("""    if(r.state==APPEND_OPEN && memcmp(r.uuid,s->uuid,EFS_OPID_UUID_LEN)) {
        s->foreign=1;return 1;""","""    if(r.state==APPEND_OPEN && memcmp(r.uuid,s->uuid,EFS_OPID_UUID_LEN)) {
        fprintf(stderr,"TMP-DBG append_foreign_cb:%d OPEN row of uuid %02x%02x%02x%02x epoch=%u seq=%llu off=%llu len=%llu; requester uuid %02x%02x%02x%02x\\n",__LINE__,r.uuid[0],r.uuid[1],r.uuid[2],r.uuid[3],r.epoch,(unsigned long long)r.seq,(unsigned long long)r.off,(unsigned long long)r.len,s->uuid[0],s->uuid[1],s->uuid[2],s->uuid[3]);
        s->foreign=1;return 1;""")
sub("""        if (seq2 != seqs[i])
            return EFS_ERR_BUSY;
    }
    rc = load_append_cur(kv, ino, row.generation, &cur);""","""        if (seq2 != seqs[i]) {
            fprintf(stderr,"TMP-DBG append_reserve_inner:%d BUSY lane %u sequence moved ino=%llu\\n",__LINE__,i,(unsigned long long)ino);
            return EFS_ERR_BUSY;
        }
    }
    rc = load_append_cur(kv, ino, row.generation, &cur);""")
sub("""        if (rc > 0)
            return EFS_ERR_BUSY;
        if (rc < 0)
            return rc;
    }
    eof = max_u64(phys, cur.watermark);""","""        if (rc > 0) {
            fprintf(stderr,"TMP-DBG append_reserve_inner:%d BUSY foreign OPEN ino=%llu nopen=%u len=%llu requester uuid %02x%02x%02x%02x\\n",__LINE__,(unsigned long long)ino,(unsigned)cur.nopen,(unsigned long long)len,op->client_uuid[0],op->client_uuid[1],op->client_uuid[2],op->client_uuid[3]);
            return EFS_ERR_BUSY;
        }
        if (rc < 0)
            return rc;
    }
    eof = max_u64(phys, cur.watermark);""")
sub("""    hole = (outcome != EFS_META_APPEND_COMPLETED);
    rsv.state = APPEND_DONE;""","""    hole = (outcome != EFS_META_APPEND_COMPLETED);
    fprintf(stderr,"TMP-DBG meta_append_resolve:%d OPEN->DONE ino=%llu off=%llu len=%llu outcome=%d uuid %02x%02x%02x%02x\\n",__LINE__,(unsigned long long)ino,(unsigned long long)off,(unsigned long long)rsv.len,outcome,rsv.uuid[0],rsv.uuid[1],rsv.uuid[2],rsv.uuid[3]);
    rsv.state = APPEND_DONE;""")
sub("""            c->value[44]=APPEND_DONE;c->value[45]=EFS_META_APPEND_COMPLETED;
            r.state=APPEND_DONE;""","""            c->value[44]=APPEND_DONE;c->value[45]=EFS_META_APPEND_COMPLETED;
            fprintf(stderr,"TMP-DBG catchup:%d OPEN->DONE off=%llu len=%llu published=%llu uuid %02x%02x%02x%02x\\n",__LINE__,(unsigned long long)r.off,(unsigned long long)r.len,(unsigned long long)s->published,r.uuid[0],r.uuid[1],r.uuid[2],r.uuid[3]);
            r.state=APPEND_DONE;""")
open(p, 'w').write(s)
