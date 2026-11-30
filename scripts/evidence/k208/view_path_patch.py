#!/usr/bin/env python3
"""K208, evidence only, never merged: in a throwaway copy of the tree, log why a stale round asks the writer view (the
path that pauses up to 3.15 s). With EFS_REPORT_DBG=1 the client prints, for each chunk that asks, the file's newest
epoch seen (0 = no reply showed one), the epoch the record carries, and whether it captured it; after the call, what
the view holds for that file (rc, its epoch; ino 0 or another file = this chunk did not reach the view).

    python3 view_path_patch.py TREE"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/client/write.c'
s = p.read_text()
old = '''        int owned_retry = passed || obj.publish_epoch < newest ? 0 :
'''
new = '''        if (dbg && !(passed || obj.publish_epoch < newest))
            fprintf(stderr, "k208-view ino=%llu ci=%u newest=%llu record=%llu captured=%d\\n",
                    (unsigned long long)pp[i].ino, pp[i].ci, (unsigned long long)newest,
                    (unsigned long long)obj.publish_epoch,
                    !!(obj.publish_flags & EFS_CHUNK_REC_F_CAPTURED_EPOCH));
''' + old
after = '''        if (owned_retry<0) { error=owned_retry;break; }
'''
answer = '''        if (dbg && !(passed || obj.publish_epoch < newest))
            fprintf(stderr, "k208-answer ci=%u view_ino=%llu rc=%d authority=%llu retry=%d\\n", pp[i].ci,
                    (unsigned long long)reuse.ino, reuse.rc,
                    (unsigned long long)reuse.authority.authority_epoch, owned_retry);
''' + after
assert s.count(old) == 1 and s.count(after) == 1, 'pattern not found once'
p.write_text(s.replace(old, new).replace(after, answer))
print('patched', p)
