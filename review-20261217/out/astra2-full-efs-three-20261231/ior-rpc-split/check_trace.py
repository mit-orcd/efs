from pathlib import Path
import sys, tempfile,json,csv,importlib.util,subprocess
script=Path(__file__).resolve().with_name('trace.py')
spec=importlib.util.spec_from_file_location('tr',script)
tr=importlib.util.module_from_spec(spec);spec.loader.exec_module(tr)
def write_rows(path,fields,records):
 with path.open('w') as f:
  csv.writer(f,delimiter='\t',lineterminator='\n').writerows([fields]+records)
with tempfile.TemporaryDirectory(dir='.') as d:
 folder=Path(d)/'r08'
 summary=folder/'summary';summary.mkdir(parents=True)
 tag='128-tcp-ib'
 ev=folder/'evidence'
 cli=ev/'fcstor003'/tag/'r1';cli.mkdir(parents=True)
 (folder/'options.json').write_text(json.dumps(dict(legs=[tag],reps=1)))
 uuid='0123456789abcdef'*2
 vuuid='b'*32
 for k,u in [('write',uuid),('verify',vuuid)]:
  (cli/(k+'.mount.log')).write_text('session uuid='+u+' epoch=1\n'+''.join(f'  node id={i+1} 172.16.223.{ip}:2635{i+1}\n' for i,ip in enumerate(tr.HOSTS)))
 cf=cli/'admit-client.tsv'
 for h in tr.HOSTS.values():
  (ev/h/tag).mkdir(parents=True)
  write_rows(ev/h/tag/'admit-server.tsv',tr.SERVER,[])
 sf=ev/'fcstor007'/tag/'admit-server.tsv'
 client=[[uuid,1,1,3,0,0,1,0,8,901,50,50,800],[uuid,1,5,1,2,0,1,0,5,1005,80,40,880]]
 server=[[uuid,1,1,3,0,0,0,700,660,40],[uuid,1,5,1,2,0,0,600,550,20],[vuuid,1,1,3,0,0,0,400,300,10],[uuid,1,1,3,0,1,0,140,130,90]]
 def counts(n,ns,conn,ex,batch):
  return dict(tickets=n,attempted_tickets=n,attempts=1,batches=int(batch),batch_tickets=n if batch else 0,singles=int(not batch),fallbacks=int(not batch),rpc_errors=0,rejected=0,conn_ns=n*conn,exchange_ns=n*ex,batch_ns=n*ns if batch else 0,single_ns=0 if batch else ns,send_ns=ns if batch else 0)
 a=counts(3,1050,8,901,True)
 b=counts(1,1120,5,1005,False)
 ids=dict(arm='r08',case=tag,rep='1')
 tr.save(summary/'groups.csv',[dict(**ids,group=0,**a),dict(**ids,group=2,**b)])
 tr.save(summary/'admission.csv',[dict(**ids,**{k:a[k]+b[k] for k in a})])
 def run(c=client,s=server):
  write_rows(cf,tr.CLIENT,c)
  write_rows(sf,tr.SERVER,s)
  return tr.analyze(folder)
 r,=run()
 write_rows(cf,tr.CLIENT+tr.TCP,[row+[1,2,3,201000] for row in client])
 assert tr.analyze(folder)==[r]
 write_rows(cf,tr.CLIENT+tr.TCP,[row+[1,3,2,201000] for row in client])
 try:tr.analyze(folder)
 except ValueError as exc:assert 'bad TCP_INFO' in str(exc)
 else:raise RuntimeError('accepted decreasing TCP retransmit count')
 run()
 assert r['client_us']==.1425 and r['rpc_us']==1.0675 and r['transport_us']==.25 and r['server_us']==.675
 assert r['call_rpc_us']==1.085 and r['call_transport_us']==.3 and r['call_client_us']==.135
 assert r['server_p50_us']==.7 and r['server_p99_us']==.7 and r['transport_p99_us']==.4
 assert len(list(csv.DictReader((summary/'trace_other.csv').open())))==2
 assert len(list(csv.DictReader((summary/'trace_sizes.csv').open())))==2
 def patch(rows,i,k,v):
  changed=[x.copy() for x in rows];changed[i][k]=v
  return changed
 for changes in [dict(c=client[:1]),dict(s=server[1:]),dict(s=server+server[:1]),dict(c=client+client[:1]),dict(s=patch(server,0,7,901)),dict(s=patch(server,0,8,701)),dict(c=patch(client,0,5,1)),dict(c=patch(client,0,7,-1)),dict(c=patch(client,0,10,-2)),dict(c=patch(client,0,6,2)),dict(c=patch(client,0,8,9)),dict(c=patch(client,0,9,899)),dict(s=patch(server,0,6,-1)),dict(s=patch(server,0,0,'b'*32)),dict(s=patch(server,0,5,1))]:
  try:run(**changes)
  except ValueError as exc:print('expected',str(exc)[:85])
  else:raise RuntimeError(('missed',changes))
 run()
 subprocess.run([sys.executable,'-B',str(script),str(folder)],check=True)
