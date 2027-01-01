"""Describe transport residual outliers on strictly paired RPCs, counting calls once."""
from pathlib import Path
import sys
import json
from trace import mount_sessions,servers,join,save

def tails(folder):
    opts=json.loads((folder/'options.json').read_text())
    ev=folder/'evidence'
    records=[]
    for t in opts['legs']:
        base=ev/'fcstor003'/t
        sessions=mount_sessions(base)
        direct,_=servers(ev,t,sessions)
        for i in range(1,opts['reps']+1):
            rows=join(base,str(i),sessions,direct)
            q=max(rows,key=lambda x:x['transport'])
            record=dict(arm=folder.name,case=t,rep=i,calls=len(rows))
            full=[x for x in rows if x['n']==32]
            record.update(full_calls=len(full),full_submit_ns=sum(x['submit'] for x in full),
                          full_server_ns=sum(x['server'] for x in full))
            for ms in (1,10,100):
                sel=[x for x in rows if x['transport']>=ms*1000000]
                record['calls_ge_%dms'%ms]=len(sel)
                record['tickets_ge_%dms'%ms]=sum(x['n'] for x in sel)
                record['transport_ns_ge_%dms'%ms]=sum(x['n']*x['transport'] for x in sel)
            record.update(max_residual_ns=q['transport'],max_call_tickets=q['n'],
                          max_call_send_ns=q['send'],max_call_await_ns=q['await_ns'],
                          max_call_recv_ns=q['recv'],max_call_server_ns=q['server'],
                          max_call_reply_send_ns=q['reply_send'])
            if 'tcp_valid' in q:
                measured=[x for x in rows if x['tcp_valid']]
                if 'rdma' in t:
                    assert not measured
                else:
                    changed=[x for x in measured if x['tcp_after']>x['tcp_before']]
                    record.update(tcp_info_samples=len(measured),
                                  calls_with_retrans=len(changed),
                                  retrans_sum=sum(x['tcp_after']-x['tcp_before'] for x in changed),
                                  calls_ge_100ms_with_retrans=sum(x['transport']>=100000000 for x in changed),
                                  max_call_tcp_retrans=(q['tcp_after']-q['tcp_before']) if q['tcp_valid'] else '',
                                  max_call_tcp_rto_us=q['tcp_rto'] if q['tcp_valid'] else '')
            records.append(record)
    for r in records:
        for field in ('tcp_info_samples','calls_with_retrans','retrans_sum',
                      'calls_ge_100ms_with_retrans','max_call_tcp_retrans','max_call_tcp_rto_us'):
            r.setdefault(field,'')
    save(folder/'summary'/'tails.csv',records)
    return records
if __name__=='__main__':
    for folder in sys.argv[1:]:
        rows=tails(Path(folder))
        print(folder,[(r['case'],r['rep'],r['calls_ge_100ms'],round(r['max_residual_ns']/1e6,2)) for r in rows])
