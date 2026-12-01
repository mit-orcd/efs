#!/usr/bin/env python3
"""K211 measurement only, never committed to src/: efsd names the record that refuses a publication unit's PREPARE.

unit_refusal_hooks.py TREE, then make efsd there; run with EFS_RECEIPT_TRACE=1 and read with report_refusals.py.
Added lines, with no other change:
  k211 unit-start ino seq t       the transaction a REPORT's publication unit runs under (seq: the id's counter, as in
                                  the report-receipt line)
  k211 prep t kind key ino rc why holder
                                  every PREPARE this member applied; for rc BUSY, `why` is the file:line of the last
                                  EFS_ERR_BUSY the apply evaluated and `holder` the transaction whose intent it met
                                  (zero: the check that refused names no intent)
  k211 turn ino open              an append reservation that met a file's running turn (piece 3); open=0: answered BUSY
"""
import re
import sys
from pathlib import Path

tree = Path(sys.argv[1])
text = path = None


def load(rel):
    global path, text
    path = tree / rel
    text = path.read_text()


def sub(old, new):
    global text
    assert text.count(old) == 1, (path.name, old, text.count(old))
    text = text.replace(old, new)


def mark():
    """Every EFS_ERR_BUSY used as a value records its own place; the line count stays."""
    global text
    text, n = re.subn(r'(?<!==)(?<!!=)(?<!== )(?<!!= )(?<!case )\bEFS_ERR_BUSY\b', 'K211B', text)
    assert n, path.name


load('include/efs/common.h')
at = text.index('\n', text.index('#define EFS_ERR_BUSY'))
text = (text[:at] + '\nextern __thread const char *k211_why;\nextern __thread unsigned char k211_holder[16];\n'
        '#define K211_STR2(x) #x\n#define K211_STR(x) K211_STR2(x)\n'
        '#define K211B (k211_why = __FILE__ ":" K211_STR(__LINE__), EFS_ERR_BUSY)' + text[at:])
path.write_text(text)

for rel in ('src/meta/meta_apply/publish.c', 'src/meta/meta_apply/pub_stage.c', 'src/meta/meta_apply/rows.c'):
    load(rel)
    mark()
    path.write_text(text)

load('src/meta/txn.c')
mark()
# the intent's value begins with its owner's id
sub('    rc = efs_kv_get(kv, ik, il, &byte, &n);\n    if (rc == EFS_OK || rc == EFS_ERR_INVAL)\n',
    '    { uint8_t v[VAL_MAX]; uint32_t vn = sizeof(v); if (efs_kv_get(kv, ik, il, v, &vn) == EFS_OK && vn >= 16) '
    'memcpy(k211_holder, v, 16); } rc = efs_kv_get(kv, ik, il, &byte, &n);\n    if (rc == EFS_OK || rc == EFS_ERR_INVAL)\n')
text, n = re.subn(r'if \(!same_txid\((have\.bytes|owner\.bytes) ?, ?t\)\) return K211B;',
                  r'if (!same_txid(\1, t)) return memcpy(k211_holder, \1, 16), K211B;', text)
assert n >= 1
sub('int efs_txn_apply_prepare(struct efs_kv *kv, int kind,', 'static int k211_prepare(struct efs_kv *kv, int kind,')
text += '''
__thread const char *k211_why;
__thread unsigned char k211_holder[16];
void efs_telemetry_log(int critical, const char *format, ...);

static unsigned long long k211_be(const unsigned char *p)
{
    unsigned long long v = 0;
    for (int i = 0; i < 8; i++)
        v = v << 8 | p[i];
    return v;
}

int efs_txn_apply_prepare(struct efs_kv *kv, int kind, const struct efs_txid *t,
                          const struct efs_txn_parts *p, const uint8_t *key,
                          uint32_t klen, const uint8_t *pay, uint32_t plen)
{
    k211_why = 0;
    memset(k211_holder, 0, sizeof(k211_holder));
    int rc = k211_prepare(kv, kind, t, p, key, klen, pay, plen);
    if (t && key && klen >= 11)
        efs_telemetry_log(0, "k211 prep t=%016llx%016llx kind=%d key=%u ino=%llu rc=%d why=%s holder=%016llx%016llx\\n",
                          k211_be(t->bytes), k211_be(t->bytes + 8), kind, (unsigned)key[2], k211_be(key + 3), rc,
                          rc == EFS_ERR_BUSY && k211_why ? k211_why : "-", k211_be(k211_holder),
                          k211_be(k211_holder + 8));
    return rc;
}
'''
path.write_text(text)

load('src/server/raft_host.c')
sub('    rc = host_pub_unit_txn(u, nunits, session, pubid, &t, &parts);\n    if (rc != EFS_OK)\n        return rc;\n',
    '    rc = host_pub_unit_txn(u, nunits, session, pubid, &t, &parts);\n    if (rc != EFS_OK)\n        return rc;\n'
    '    {\n        unsigned long long hi = 0, lo = 0;\n        for (int b = 0; b < 8; b++)\n'
    '            hi = hi << 8 | t.bytes[b], lo = lo << 8 | t.bytes[8 + b];\n'
    '        efs_telemetry_log(0, "k211 unit-start ino=%llu seq=%llu t=%016llx%016llx\\n", (unsigned long long)u->ino,\n'
    '                          (unsigned long long)(pubid ? pubid->seq : 0), hi, lo);\n    }\n')
# piece 3: each reservation that met a running turn, and whether the mount's own OPEN reservation let it through
if 'efs_aq_held(&host_writer_turn' in text:
    sub('rc=efs_aq_held(&host_writer_turn,ino) && !host_append_holds_open(h,ino,len,&q) ?\n',
        'int k211_held=efs_aq_held(&host_writer_turn,ino),k211_open=k211_held&&host_append_holds_open(h,ino,len,&q);\n'
        '        if(k211_held)efs_telemetry_log(0,"k211 turn ino=%llu open=%d\\n",(unsigned long long)ino,k211_open);\n'
        '        rc=k211_held&&!k211_open ?\n')
path.write_text(text)
print('patched', tree)
