"""Build a separate small mounted test from the series driver. No IOR run."""
from pathlib import Path
import sys
base=Path(sys.argv[1]).read_text()
def edit(a,b):
    global base
    assert base.count(a)==1,a
    base=base.replace(a,b)
edit("if state['leaders']==[0,0]:","if state['leaders']==[0,1]:")
edit("if ix and k not in moved:", """target = state['ids'][k//2]
                    if ix!=k//2 and k not in moved:""")
edit("'raft-step-down',ep[ix],str(k),'1'", "'raft-step-down',ep[ix],str(k),str(target)")
edit("source=ep[ix],target=1","source=ep[ix],target=target")
edit('both groups must be led by fcstor007','expected group 0 on fcstor007 and group 2 on fcstor008')
lo=base.index('def client_snapshot(')
hi=base.index('def series():',lo)
base=base[:lo]+'''def trial(rep):
    import hashlib
    import concurrent.futures
    def file(rank,write):
        p=mnt/('remote-%02d'%rank)
        h=hashlib.sha256()
        with p.open('xb' if write else 'rb') as f:
            for off in range(16):
                block=hashlib.shake_256(('%s/%d/%d'%(tag,rank,off)).encode()).digest(2**20)
                if write:
                    assert f.write(block)==len(block)
                else:
                    assert f.read(len(block))==block
                h.update(block)
            if write:
                f.flush()
                os.fsync(f.fileno())
            else:
                assert not f.read(1)
        return h.hexdigest()
    assert rep==1
    for phase in ('write','verify'):
        with mount(phase), case(phase):
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                digests=list(pool.map(lambda rank:file(rank,phase=='write'),range(6)))
            log(phase=phase,sha256=digests)
    log(success=True)
''' +base[hi:]
edit('                for rep in range(1,mixed+1):\n                    mixed_trial(rep)','                assert not mixed')
compile(base,'driver.py','exec')
with Path(sys.argv[2]).open('x') as out:
    out.write(base)
