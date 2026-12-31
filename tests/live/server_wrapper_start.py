#!/usr/bin/env python3
"""W78 real wrapper startup must retain unrelated processes behind stale records."""
import os,hashlib,json,os,shutil,socket,subprocess,sys,tempfile,time
from pathlib import Path
source=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(source/'tests'))
from store_root import store_root
from k33_daemons import free_port
# The stores, under EFS_STORE_ROOT: removed on success, kept and printed on failure (K25).
work=Path(tempfile.mkdtemp(prefix='efs-wrapper-start-',dir=store_root()));passed=False
unrelated=subprocess.Popen(['sleep','180']);dead=subprocess.Popen(['true']);dead.wait(5)
rows=[]
try:
    for label,value in [('invalid','not-a-pid'),('unrelated',str(unrelated.pid)),('dead',str(dead.pid))]:
        root=work/label;root.mkdir()
        port=free_port('127.0.0.1')
        subprocess.run(['bash',str(source/'scripts/server.sh'),'init',f'127.0.0.1:{port}',str(root)],cwd=source,check=True,timeout=30)
        (root/'log').mkdir();pidfile=root/'log/efsd.pid';pidfile.write_text(value)
        start=['bash',str(source/'scripts/server.sh'),f'127.0.0.1:{port}',str(root),'--discovery-port','0']
        try:
            with (work/(label+'-start.log')).open('w') as out:
                subprocess.run(start,cwd=source,stdout=out,stderr=subprocess.STDOUT,check=True,timeout=15)
            pid=int(pidfile.read_text());assert pid!=unrelated.pid and unrelated.poll() is None
            # server.sh returns 1 s after launch; a loaded VM can take longer
            # to listen. SIGTERM before serving is not an orderly stop.
            for attempt in range(150):
                try:
                    with socket.create_connection(('127.0.0.1',port),2):break
                except ConnectionRefusedError:
                    assert attempt<149,'efsd did not listen within 30 s'
                    time.sleep(.2)
            stamp=json.loads(Path(str(pidfile)+'.identity').read_text())
            assert Path(stamp['exe']).resolve()==(source/'efsd').resolve()
            rows.append(dict(case=label,daemon_pid=pid,unrelated_pid=unrelated.pid,stamp=stamp,port=port))
        finally:
            with (work/(label+'-stop.log')).open('w') as out:
                # No check here: a failure above must not be masked by its stop.
                stopped=subprocess.run(['bash',str(source/'scripts/server.sh'),'stop',str(root)],cwd=source,stdout=out,stderr=subprocess.STDOUT,timeout=90)
        stop_log=(work/(label+'-stop.log')).read_text()
        assert stopped.returncode==0,(stopped.returncode,stop_log)
        assert unrelated.poll() is None and not pidfile.exists()
        assert f'efsd PID {pid} stopped, orderly (rc 0' in stop_log,stop_log
        assert not (Path('/proc')/str(pid)).exists() or (Path('/proc')/str(pid)/'stat').read_text().rsplit(')',1)[1].split()[0]=='Z'
        print('wrapper real start/stop:',label,'unrelated process retained PASS',flush=True)
    (work/'result.json').write_text(json.dumps(dict(cases=rows,binary_sha256=hashlib.sha256((source/'efsd').read_bytes()).hexdigest(),passed=True),indent=2))
    passed=True
finally:
    if unrelated.poll() is None:unrelated.terminate();unrelated.wait(5)
    if passed and not os.environ.get("EFS_TEST_KEEP_WORK"):shutil.rmtree(work,ignore_errors=True)
    else:print('Evidence kept:',work,flush=True)
