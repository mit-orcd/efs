#!/usr/bin/env python3
"""K211: do first pins ever see an append cursor in flight without an intent on the inode row? A measurement patch.

Run from the root of a tree copy, then build efsd and run a workload with K211_PINLOG=FILE in the servers' environment.
Each first pin that arrives while another transaction holds an intent on the append cursor appends one line to FILE:
row=1 the inode row held an intent too (the pin is refused by that), row=0 it did not. The patch changes no answer.
"""
from pathlib import Path

p = Path('src/meta/meta_apply/pub_stage.c')
s = p.read_text()
at = '    /* K211: past an open reservation\'s bound'
assert s.count(at) == 1
probe = '''    {
        const char *log = getenv("K211_PINLOG");
        uint8_t ck[EFS_KV_KEY_MAX];
        uint32_t cl = 0;
        if (log && efs_kv_key_append_cur(shard, ino, row.generation, ck, &cl) == EFS_OK &&
            efs_txn_key_exclusive(kv, ck, cl) == EFS_ERR_BUSY) {
            FILE *f = fopen(log, "a");
            if (f) {
                fprintf(f, "cursor-in-flight row=%d\\n", efs_txn_key_exclusive(kv, key, klen) == EFS_ERR_BUSY);
                fclose(f);
            }
        }
    }
'''
s = s.replace(at, probe + at)
s = '#include <stdio.h>\n#include <stdlib.h>\n' + s
p.write_text(s)
print('patched')
