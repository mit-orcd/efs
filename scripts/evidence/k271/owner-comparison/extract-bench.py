from pathlib import Path
import subprocess
import sys

repo, revision, out = sys.argv[1:]
def source(path):
    return subprocess.check_output(["git", "-C", repo, "show", f"{revision}:{path}"], text=True)
def span(s, start, stop):
    a = s.index(start)
    return s[a:s.index(stop,a)]
txn=source("src/meta/txn.c")
pub=source("src/meta/meta_apply/pub_stage.c")
includes='#include <string.h>\n#include "efs/txn.h"\n#include "efs/meta_apply.h"\n#include "efs/byteorder.h"\n'
parser=span(txn,"static int parts_ok(","static int same_txid(")+span(txn,"static int parse_parts_txid(","/* Gate target intents")
defs=span(pub,"#define PUB_PIN_KEY_LEN","int efs_meta_pub_stage_encode")
encode=span(pub,"int efs_meta_pub_stage_encode","int efs_meta_pub_stage_decode")
callback=span(pub,"struct pub_stage_scan {","static int pub_stage_scan(")
owner=callback[callback.index("static int pub_stage_scan_cb("):].replace("pub_stage_scan_cb","foreign_first_cb")
old="""        efs_txn_record_head_parse(val, vlen, &owner, NULL, &used) != EFS_OK ||
        memcmp(owner.bytes, a->t.bytes, EFS_TXN_ID_LEN))"""
new="""        vlen < EFS_TXN_ID_LEN + 1u ||
        memcmp(val, a->t.bytes, EFS_TXN_ID_LEN) ||
        efs_txn_record_head_parse(val, vlen, &owner, NULL, &used) != EFS_OK)"""
assert old in owner
out=Path(out)
(out/"parser.c").write_text(includes+parser)
(out/"callbacks.inc").write_text(defs+encode+callback+owner.replace(old,new))
