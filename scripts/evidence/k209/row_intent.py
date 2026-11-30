#!/usr/bin/env python3
"""K209 evidence only: the late mark of a retired COMMIT while another transaction holds an intent on the inode row.

row_intent.py TREE OUT.c writes tests/test_pub_stage.c of TREE with probe_row_intent() added and called first;
compile OUT.c as the Makefile compiles tests/test_pub_stage and run it: two `probe other_intent=` lines come first.
"""
import sys
from pathlib import Path

PROBE = r'''/* K209 evidence only: late mark of a retired COMMIT while another txn holds an intent on the inode row */
static void probe_row_intent(int intent)
{
    struct fixture f;
    struct efs_txid t, o;
    struct efs_meta_pub p0, p1;
    uint8_t key[EFS_KV_KEY_MAX], row[EFS_TXN_VALUE_MAX];
    uint32_t kl = 0, n = sizeof(row);
    setup(&f);
    mint(&t, 90);
    mint(&o, 91);
    struct efs_txn_parts parts = parts_for(&f, &t), op = parts_for(&f, &o);
    p0 = pub_of(&f, 0, 0xA0, 0xA1);
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK && prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK &&
          efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK, "probe: publish and retire");
    p1 = pub_of(&f, EFS_META_LANES, 0, 0xB7);
    int a = prep_chunk(&f, &t, &parts, &p1);
    CHECK(efs_kv_key_inode(f.ish, f.ino, key, &kl) == EFS_OK && efs_kv_get(f.kv, key, kl, row, &n) == EFS_OK, "probe: row");
    int h = intent ? efs_txn_prepare_excl_value(f.kv, &o, &op, key, kl, row, n, EFS_TXN_PUT, row, n) : 0;
    int b = prep_pin(&f, &t, &parts, f.row.content_epoch);
    int e = intent ? efs_txn_decide_parts(f.kv, f.ish, &o, &op, EFS_TXN_ABORT) : 0;
    int g = intent ? efs_txn_resolve(f.kv, &o, f.ish, EFS_TXN_ABORT) : 0;
    int s = shrink(&f);
    int d = efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT);
    int r = efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT);
    printf("probe other_intent=%d: stage=%d intent=%d late_pin=%d abort=%d,%d shrink=%d decide=%d resolve(ish)=%d stage_left=%d\n",
           intent, a, h, b, e, g, s, d, r, k209_staged(&f, EFS_META_LANES));
    efs_kv_mem_free(f.kv);
}

'''

text = (Path(sys.argv[1]) / 'tests/test_pub_stage.c').read_text()
for old, new in (('static void test_k209_late_prepare(void)\n', PROBE + 'static void test_k209_late_prepare(void)\n'),
                 ('int main(void)\n{\n', 'int main(void)\n{\n    probe_row_intent(1);\n    probe_row_intent(0);\n')):
    assert text.count(old) == 1, old
    text = text.replace(old, new, 1)
Path(sys.argv[2]).write_text(text)
