from pathlib import Path
import sys,tempfile
from workload import commands,bounded,run
r=Path('/unused');a=commands(r,r,r,r,None,0)
assert a[-6:]==['--filter','truncate_big_o_trunc_honest','--jobs','1','--results','/unused/truncate.tsv']
assert '--timeout-s' not in a
assert commands(r,r,r,r,3,87)[-4:]==['enomem-private-3','87','351','attributes']
try:run(r,r,r,r);raise AssertionError('admission bypass')
except RuntimeError:pass
with tempfile.TemporaryDirectory() as tmp:
 p=Path(tmp)
 assert bounded([sys.executable,'-c','pass'],p/'pass.log',2)['exit']==0
 x=bounded([sys.executable,'-c','import time;time.sleep(20)'],p/'timeout.log',.1)
 assert x['timeout'] and x['exit']!=0
print('PASS: exact original case/deadline and seed/slot selection; no unadmitted run; owned child timeout')
