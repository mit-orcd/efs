#!/usr/bin/env python3
"""Bounded private three-member TCP/FUSE H capture; never touches existing processes."""
import argparse,json,os,pathlib,re,signal,socket,subprocess,time,traceback,hashlib
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument('--source',type=pathlib.Path,required=True)
ap.add_argument('--evidence',type=pathlib.Path,required=True)
ap.add_argument('--port',type=int,default=28470)
a=ap.parse_args();src=a.source.resolve();ev=a.evidence.resolve()
assert 1024<=a.port<=65533
assert ev.is_dir() and (ev/'gh-manifest.json').is_file()
assert json.loads((ev/'gh-manifest.json').read_text())['output_prefix']==str(ev/'server')
work=ev/'run';work.mkdir();mnt=work/'mnt';mnt.mkdir()
env=dict(os.environ,EFS_TRANSPORT='tcp',TMPDIR=str(work));host=socket.gethostname().encode().hex()
processes=[]; roster=[]; logs=[]; manifest=json.loads((ev/'gh-manifest.json').read_text()); result={'status':'FAIL','commands':[],'files':[],'exits':[]}; port=a.port; client=None

def interrupt(signum,frame):
 raise TimeoutError('runner interrupted or deadline expired')
signal.signal(signal.SIGTERM,interrupt);signal.signal(signal.SIGALRM,interrupt);signal.alarm(180)

def save():
 manifest['participants']=roster;manifest['expected_files']=[f['id'] for f in result['files']]
 (ev/'h-roster.json').write_text(json.dumps(manifest,indent=2));(ev/'run.json').write_text(json.dumps(result,indent=2))
def start(args,name,instrumented=True):
 args=list(map(str,args)); result['commands'].append(args);f=(ev/(name+'.log')).open('wb');logs.append(f)
 p=subprocess.Popen(args,env=env,stdout=f,stderr=f);processes.append((name,p))
 if instrumented:roster.append([host,p.pid])
 save();return p
def command(args,name,instrumented=False,timeout=20):
 p=start(args,name,instrumented)
 try: rc=p.wait(timeout=timeout)
 except subprocess.TimeoutExpired:p.kill();p.wait();raise
 assert rc==0 or name.startswith('form-'),(name,rc);return (ev/(name+'.log')).read_text()
def wait(pred,label,seconds=30):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  if pred():return
  time.sleep(.1)
 raise RuntimeError(label+' deadline')
def serving(i):
 assert processes[i][1].poll() is None,'daemon exited'
 try:
  with socket.create_connection(('127.0.0.1',port+i),timeout=.2):return True
 except OSError:return False
try:
 for i in range(3):
  with socket.socket() as s:s.bind(('127.0.0.1',port+i))
 for i in range(3):
  root=work/('n'+str(i+1));root.mkdir();ep='127.0.0.1:'+str(port+i)
  args=[src/'efsd',ep,root] if not i else [src/'efsd','--join','127.0.0.1:'+str(port),'--listen',ep,root]
  start(args+['--quota','1G','--writers','2','--discovery-port','0'],'n'+str(i+1));wait(lambda:serving(i),'listen')
 deadline=time.monotonic()+40
 for attempt in range(40):
  out=command([src/'efs-mgmt','raft-mkfs','127.0.0.1:'+str(port)],'form-'+str(attempt),True)
  if 'raft-mkfs rc=0 ' in out:break
  assert 'raft-mkfs rc=-15' in out and time.monotonic()<deadline,out
  time.sleep(.5)
 else:raise RuntimeError('formation deadline')
 client=start([src/'efs-fuse','127.0.0.1:'+str(port),mnt,'-f'],'fuse')
 wait(lambda: client.poll() is None and os.path.ismount(mnt),'mount',30)
 code='''import os,sys,json,hashlib,time
root=sys.argv[1]; rows=[]
for i in range(2):
 name='h-file-'+str(i);data=bytes([65+i])*4096;t=time.monotonic_ns()
 fd=os.open(root+'/'+name,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
 try:
  assert os.write(fd,data)==len(data);os.fsync(fd);ino=os.fstat(fd).st_ino
 finally:os.close(fd)
 with open(root+'/'+name,'rb') as f:assert f.read()==data
 rows.append(dict(name=name,ino=ino,bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),elapsed_ns=time.monotonic_ns()-t))
print(json.dumps(rows))
'''
 rows=json.loads(command(['python3','-c',code,mnt],'workload',timeout=30))
 for row in rows:
  out=command([src/'efs-mgmt','raft-lookup','127.0.0.1:'+str(port),'1',row['name']],'lookup-'+row['name'],True)
  assert 'status=0 ' in out,out
  ino=int(re.search(r'\bino=(\d+)',out)[1]);gen=int(re.search(r'\bgeneration=(\d+)',out)[1]);assert ino==row['ino'] and gen
  row['id']=[1,ino,gen];result['files'].append(row);save()
 result['status']='PASS'
except BaseException:
 result['error']=traceback.format_exc();print(result['error'],flush=True)
finally:
 signal.alarm(120)
 if client is not None:
  try:subprocess.run(['fusermount3','-u',str(mnt)],check=True,timeout=10);client.wait(timeout=30)
  except BaseException:
   result['cleanup_error']=traceback.format_exc();result['status']='FAIL'
   if client.poll() is None:client.kill();client.wait()
   subprocess.run(['fusermount3','-uz',str(mnt)],timeout=10)
 for name,p in processes[:3]:
  if p.poll() is None:p.terminate()
 stop=time.monotonic()+30
 for name,p in processes:
  if p.poll() is None:
   try:p.wait(timeout=max(.1,stop-time.monotonic()))
   except subprocess.TimeoutExpired:p.kill();p.wait();result['status']='FAIL'
  result['exits'].append([name,p.pid,p.returncode])
  if p.returncode and not name.startswith('form-'):result['status']='FAIL'
 save()
 print(json.dumps(result),flush=True)

 signal.alarm(0)
 raise SystemExit(0 if result['status']=='PASS' else 1)
