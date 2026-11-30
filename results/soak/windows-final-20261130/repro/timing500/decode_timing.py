"""Decode bounded timing mmap files; completed and in-flight work stay distinct."""
from pathlib import Path
import collections,json,struct,sys,statistics
HEADER=struct.Struct('<8sIIQQQQQ');RECORD=struct.Struct('<QIIIIQQQ');BASE=4096

def decode(path):
    path=Path(path);meta=json.loads(path.with_suffix('.json').read_text());raw=path.read_bytes()
    magic,version,cap,used,pid,mono0,epoch0,flags=HEADER.unpack_from(raw)
    assert magic==b'EFS500V1' and version==1 and used<=cap
    stages={v:k for k,v in meta['stages'].items()};rows=[];dur=collections.defaultdict(list);pending=[]
    for i in range(used):
        seq,stage,event,index,aux,when,start,end=RECORD.unpack_from(raw,BASE+i*RECORD.size)
        assert seq==i and stage in stages
        row=dict(seq=seq,stage=stages[stage],event=event,index=index,aux=aux,mono_ns=when,start_ns=start,end_ns=end)
        rows.append(row)
        if event==1:pending.append(row)
        elif event in (2,3):
            for j in range(len(pending)-1,-1,-1):
                if pending[j]['stage']==row['stage'] and pending[j]['index']==index:
                    pending.pop(j);break
            assert end>=start
            dur[row['stage']].append((end-start)/1e6)
    def pct(values,p):
        s=sorted(values);return s[min(len(s)-1,int((len(s)-1)*p))]
    totals={k:{'count':len(v),'sum_ms':sum(v),'p50_ms':pct(v,.5),'p95_ms':pct(v,.95),'max_ms':max(v)} for k,v in dur.items() if v}
    return {'path':str(path),'metadata':meta,'pid':pid,'records':used,'overflow':bool(flags),
            'attempted_file_opens':sum(r['stage']=='open' and r['event']==1 for r in rows),
            'completed_file_closes':sum(r['stage']=='context_close' and r['event']==2 for r in rows),
            'error_events':[r for r in rows if r['event']==3], 'inflight':pending,
            'last_inflight':pending[-1] if pending else None,'stages':totals,'events':rows}

if __name__=='__main__':
    out={str(Path(p)):decode(p) for p in sys.argv[1:]}
    print(json.dumps(out,indent=2))
