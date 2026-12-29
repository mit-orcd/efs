#!/usr/bin/env python3
"""K136 directory stamp semantics: new generations discard old maxima;
a delayed parent capture cannot downgrade a lane fence. Real production lane
codec/stamp functions over the memory KV; no host, FUSE, or timing assumptions.
EFS_META_SOURCE permits a baseline or mutant source without editing the tree.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('meta_apply')
def fn(head):
    a = s.index(head)
    return s[a:s.index('\n}', a) + 2]
code = r'''
#include <assert.h>
#include <stdio.h>
#include "rows.h"
''' + '\n'.join(fn(x) for x in ('void pack_lane(', 'int unpack_lane(', 'int dir_lane_stamp(')) + r'''
int main(void) {
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row dir = {.ino=1,.generation=1,.mtime_gen=6};
    uint8_t key[EFS_KV_KEY_MAX], val[LANE_VAL]; uint32_t kl=0;
    struct lane_rec before={.mtime_gen=4,.max_mtime=900,.max_ctime=950,.seq=7}, after;
    assert(!efs_kv_key_dir_lane(efs_kv_lane_shard(1,efs_kv_dir_lane("n")),1,1,efs_kv_dir_lane("n"),key,&kl));
    pack_lane(val,&before); assert(!efs_kv_put(kv,key,kl,val,sizeof(val)));
    assert(!dir_lane_stamp(kv,&dir,"n",100,key,&kl,val));
    assert(!unpack_lane(val,sizeof(val),&after));
    assert(after.mtime_gen==6 && after.max_mtime==100 && after.max_ctime==950 && after.seq==8);
    assert(!efs_kv_put(kv,key,kl,val,sizeof(val)));
    dir.mtime_gen=3; /* captured before this lane's already-applied fence */
    assert(!dir_lane_stamp(kv,&dir,"n",200,key,&kl,val));
    assert(!unpack_lane(val,sizeof(val),&after));
    assert(after.mtime_gen==6 && after.max_mtime==200 && after.seq==9);
    assert(!efs_kv_del(kv,key,kl));
    dir.mtime_gen=10; /* first stamp after a fence skipped an absent lane */
    assert(!dir_lane_stamp(kv,&dir,"n",300,key,&kl,val));
    assert(!unpack_lane(val,sizeof(val),&after));
    assert(after.mtime_gen==10 && after.max_mtime==300 && after.seq==1);
    efs_kv_mem_free(kv);
    puts("K136 stamp: generation adoption, delayed capture, absent lane PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k136-stamp-', dir=os.environ.get('TMPDIR')) as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
        '-I'+str(root/'include'), '-I'+str(root/'src/meta/meta_apply'), str(p),
        str(root/'src/kv/kv_mem.c'), str(root/'src/kv/kv_key.c'), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
