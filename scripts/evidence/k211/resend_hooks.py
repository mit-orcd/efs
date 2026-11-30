#!/usr/bin/env python3
"""K211: log lines for each attempt of a staged publication, and a one-shot altered pin claim. Patches a copy of a tree.

resend_hooks.py TREE (never commit the patched tree), then make efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client there and run
resend_claim.py from its root. Added, with no other change:
  k211 attempt txid epoch claim stages   a member starts the pin PREPARE of one attempt
  k211 verdict txid rc verdict           the answers to that attempt's PREPAREs
  k211 skew txid claim                   $K211_SKEW existed: it is removed and this one attempt's pin claims 4096 more
  k211 pin-resend txid rc have/new       a member applied a pin PREPARE and the pin already stood; rc is its answer
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])
TXID = '''            char k211_tx[2 * EFS_TXN_ID_LEN + 1];
            for (unsigned b = 0; b < EFS_TXN_ID_LEN; b++)
                snprintf(k211_tx + 2 * b, 3, "%02x", t{}bytes[b]);
'''


def patch(rel, old, new):
    p = tree / rel
    text = p.read_text()
    assert text.count(old) == 1, (rel, old, text.count(old))
    p.write_text(text.replace(old, new))


host = 'src/server/raft_host.c'
pin = '        efs_meta_pub_pin_encode(row.generation, epoch, claim, pin);\n'
patch(host, pin, '        {\n' + TXID.format('.') + '''            const char *k211_skew = getenv("K211_SKEW");
            if (k211_skew && unlink(k211_skew) == 0) {
                claim += 4096;
                fprintf(stderr, "k211 skew txid=%s claim=%llu\\n", k211_tx, (unsigned long long)claim);
            }
            fprintf(stderr, "k211 attempt txid=%s epoch=%llu claim=%llu stages=%u\\n", k211_tx,
                    (unsigned long long)epoch, (unsigned long long)claim, stages);
        }
''' + pin)
patch(host, '''#if EFS_FAULTS
    host_pub_unit_active = 1;
''', '    {\n' + TXID.format('.') + '''            fprintf(stderr, "k211 verdict txid=%s rc=%d verdict=%d\\n", k211_tx, rc, verdict);
    }
#if EFS_FAULTS
    host_pub_unit_active = 1;
''')
meta = 'src/meta/meta_apply/pub_stage.c'
patch(meta, '''    if (rc == EFS_OK)
        return pub_record_same(have, hl, t, pay, plen);
    if (rc != EFS_ERR_NOT_FOUND)
        return rc;
    /* K211:''', '''    if (rc == EFS_OK) {
        int k211_rc = pub_record_same(have, hl, t, pay, plen);
        if (hl >= plen) {
            const uint8_t *old = have + hl - plen;
''' + TXID.format('->') + '''            fprintf(stderr, "k211 pin-resend txid=%s rc=%d epoch=%llu/%llu claim=%llu/%llu\\n", k211_tx, k211_rc,
                    (unsigned long long)rd64(old + 9), (unsigned long long)epoch,
                    (unsigned long long)rd64(old + 17), (unsigned long long)rd64(pay + 17));
        }
        return k211_rc;
    }
    if (rc != EFS_ERR_NOT_FOUND)
        return rc;
    /* K211:''')
p = tree / meta
p.write_text('#include <stdio.h>\n' + p.read_text())
print('patched', tree)
