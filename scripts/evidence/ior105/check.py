import json,sys,collections,pathlib
run=pathlib.Path.home()/'orcd/scratch/efs'/sys.argv[1]
ev=[json.loads(l) for l in (run/'fcstor003/events.jsonl').read_text().splitlines()]
bad=[e for e in ev if 'invalid' in e or 'failure' in e]
legs=['128-rdma-alt857','128-tcp-alt857-ib']
ok=not bad
for t in legs:
    n=lambda k:sum(1 for e in ev if e['tag']==t and k in e)
    c=(n('completed'),n('success'),n('verify'),n('ior'),n('bench'))
    print(t,'completed,success,verify,ior,bench',c)
    ok&=c==(1,3,6,12,4)
for h in ['fcstor007','fcstor008','fcstor005','fcstor003']:
    x=(run/h/'run.exit').read_text().strip();last=(run/(h+'.steps')).read_text().split()[-1]
    print(h,x,last);ok&=x=='0' and last=='done'
for e in bad[:5]:print(e)
print('VALID' if ok else 'INVALID')
