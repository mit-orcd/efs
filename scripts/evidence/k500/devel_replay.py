#!/usr/bin/env python3
"""The cut-then-replay arm of tests/test_k38_stale_span_replay.py in devel's range representation (before K474).
Takes devel's unit and write.c from git, adds the arm, runs it. usage: devel_replay.py [COMMIT]  (default 821e1e6e0)"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
commit = sys.argv[1] if len(sys.argv) > 1 else '821e1e6e0'


def show(path):
    return subprocess.run(['git', '-C', str(root), 'show', f'{commit}:{path}'], capture_output=True, text=True,
                          check=True).stdout


ARM = r''' reset();slot.ino=INO;slot.ci=CI;slot.data=malloc(LEN);memset(slot.data,'P',LEN);slot.len=LEN;slot.have_base=1;
 slot.base_gen=NEW_BASE;slot.object_gen=slot.committed_object=NEW_BASE;slot.object_seq=slot.committed_seq=slot.snap_seq=5;
 memset((uint8_t *)slot.data+550,'F',150);slot.nrange=1;slot.roff[0]=550;slot.rlen[0]=150;slot.dirty=1;slot.wend=700;
 lost_byte=(uint64_t)CI*LEN+600;
 assert(dcache_replay_stale_ex_budgeted(INO,CI,0)==EFS_OK&&nput==1&&put_end==600);
 for(uint32_t i=0;i<LEN;i++){
  int want=i>=550&&i<600?'F':'P';
  if(put_img[i]!=want){fprintf(stderr,"K500 cut then replay: byte %u stored %d, the row has %d\n",i,put_img[i],want);exit(1);}
 }
 puts("K500 cut then replay: PASS");free(slot.data);
'''
unit = show('tests/test_k38_stale_span_replay.py')
at = unit.index(' lost_byte=UINT64_MAX;\n', unit.index(' for(int shape=0;shape<5;shape++){'))
copy = root / 'tests/_k500_devel_k38.py'  # beside the unit's own imports; removed below
with tempfile.TemporaryDirectory(prefix='efs-k500d-') as d:
    write = Path(d) / 'write.c'
    write.write_text(show('src/client/write.c'))
    copy.write_text(unit[:at] + ARM + unit[at:])
    try:
        sys.exit(subprocess.run([sys.executable, str(copy)], env=dict(os.environ, K38_WRITE_SOURCE=str(write))).returncode)
    finally:
        copy.unlink()
