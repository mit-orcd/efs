#!/usr/bin/env python3
"""Private wrapper process fixtures: no operator processes or storage."""
from pathlib import Path
import importlib.util
import json
import os
import pty
import socket
import subprocess
from fixture_work import fixture_work
import tempfile
import time
root=Path(__file__).resolve().parents[1]
helper=root/'scripts/server_processes.py'
spec=importlib.util.spec_from_file_location('processes',helper)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

# K1/R4: classification of an efsd stop from its exit record. Only an
# orderly exit with every durability barrier done is orderly.
def rec(**fields):
    base=dict(pid='4242',outcome='orderly',rc='0',phase='done',worker='none',elapsed_ms='12',
              deadline_ms='50000',put_sync='done',reclaim_journal='done',usage_flush='done',metadata_persist='done',stores='closed')
    base.update(fields);return base
assert module.classify(4242,rec())[0]=='orderly'
assert 'stopped, orderly (rc 0' in module.classify(4242,rec())[1]
forced=module.classify(4242,rec(outcome='forced',rc='3',phase='packer',worker='packer thread',
                                put_sync='not_reached',reclaim_journal='not_reached',usage_flush='not_reached',
                                stores='preserved',elapsed_ms='50003'))
assert forced[0]=='forced' and 'stopped, forced, stores preserved' in forced[1]
assert 'phase packer, worker packer thread' in forced[1] and 'put_sync not_reached' in forced[1]
# D173: a metadata-only member has no fragment barriers, and says so.
meta=rec(put_sync='not_applicable',reclaim_journal='not_applicable',usage_flush='not_applicable')
assert module.classify(4242,meta)[0]!='orderly'
assert module.classify(4242,rec(usage_flush='not_applicable'))[0]!='orderly'
assert module.classify(4242,meta,metadata_only=True)[0]=='orderly'
assert module.classify(4242,dict(meta,put_sync='done'),metadata_only=True)[0]!='orderly'
assert module.classify(4242,rec(metadata_persist='failed'))[0]!='orderly'
assert module.classify(4242,dict(meta,metadata_persist='not_applicable'),metadata_only=True)[0]!='orderly'
assert module.classify(4242,rec(outcome='barrier-failed',rc='4',put_sync='failed'))[0]=='barrier-failed'
for bad in (rec(usage_flush='failed'),rec(rc='3'),rec(outcome='forced'),rec(pid='4243'),rec(outcome='other'),None):
    outcome,message=module.classify(4242,bad)
    assert outcome!='orderly' and 'not an orderly stop' in message,(bad,outcome,message)
assert module.classify(4242,None)[0]=='unknown'
assert module.OUTCOME_RC=={'orderly':0,'forced':3,'barrier-failed':4,'unknown':4}
assert module.exit_record_path({'args':['efsd','127.0.0.1:1','/a,/b']})==Path('/a/log/efsd.exit')
# D173: a metadata-only member keeps its record in its member store.
assert module.exit_record_path({'args':['efsd','--metadata-only','127.0.0.1:1','/a']})==Path('/a/mdraft/log/efsd.exit')
# K33 CLI: the storage is the last positional; the port is ADDR:PORT's or --listen's.
assert module.efsd_args(['efsd','--quota','1G','10.0.0.1:17432','/a,/b','--writers','2'])==('17432','/a')
assert module.efsd_args(['efsd','--join','10.0.0.1:17432','--listen','10.0.0.2:17500','/c'])==('17500','/c')
assert module.efsd_args(['efsd','--join','/d','--meta-storage','/m'])==(None,'/d')
assert module.efsd_args(['efsd','--join','10.0.0.1:17432','/e'])==(None,'/e')
with fixture_work(prefix='efs-exit-record-') as work:
    path=Path(work)/'efsd.exit'
    assert module.read_exit_record(path) is None
    path.write_text('garbage\npid=1\n');assert module.read_exit_record(path) is None
    path.write_text('efsd-exit 1\npid=7\noutcome=forced\nworker=a=b\n')
    assert module.read_exit_record(path)=={'pid':'7','outcome':'forced','worker':'a=b'}
print('exit classification: orderly only with rc 0 and every barrier done; forced/barrier/unknown/stale refused PASS')

# A fake efsd: on SIGTERM, --exit-mode orderly|forced writes this process's
# exit record and exits 0|3; none dies of the signal without a record.
FAKE=r'''
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static const char *storage,*mode="none";
static volatile sig_atomic_t stop;
static void done(int s){(void)s;stop=1;}
int main(int argc,char **argv){
 storage=argv[argc-1]; /* positional STORAGE comes last here */
 for(int i=1;i+1<argc;i++){if(!strcmp(argv[i],"--exit-mode"))mode=argv[i+1];}
 signal(SIGINT,SIG_DFL);
 if(!strcmp(mode,"none")){signal(SIGTERM,SIG_DFL);for(;;)pause();}
 signal(SIGTERM,done);while(!stop)pause();
 int forced=!strcmp(mode,"forced");char path[4096];snprintf(path,sizeof path,"%s/log/efsd.exit",storage);
 FILE *f=fopen(path,"w");if(!f)return 9;
 fprintf(f,"efsd-exit 1\npid=%ld\noutcome=%s\nrc=%d\nphase=%s\nworker=%s\nelapsed_ms=50001\ndeadline_ms=50000\n"
   "put_sync=%s\nreclaim_journal=%s\nusage_flush=%s\nmetadata_persist=done\nstores=%s\n",(long)getpid(),forced?"forced":"orderly",forced?3:0,
   forced?"reclaim":"done",forced?"reclaim journal, deleter and recovery threads":"none",
   "done",forced?"stuck":"done",forced?"not_reached":"done",forced?"preserved":"closed");
 fclose(f);return forced?3:0;
}
'''
with fixture_work(prefix='efs-owner-') as work:
    directory=Path(work);storage=directory/'store';storage.mkdir();(storage/'log').mkdir()
    (storage/'mdraft').mkdir();(storage/'mdraft/identity.bin').touch()  # server.sh runs an unnamed store in the foreground (K498)
    # nohup can give this Python runner an ignored SIGINT disposition. The
    # fake perf must model a recorder that handles SIGINT, not inherit ignore.
    source=directory/'process.c';source.write_text(FAKE)
    binary=directory/'efsd'
    subprocess.run(['cc',str(source),'-o',str(binary)],check=True)
    unrelated=subprocess.Popen(['sleep','120'])
    daemon=subprocess.Popen([str(binary),'127.0.0.1:21950',str(storage)])
    pidfile=storage/'log/efsd.pid'
    def wrapper():
        subprocess.run(['bash',str(root/'scripts/server.sh'),'stop',str(storage)],check=True,timeout=10)
    try:
        wrapper() # Absent record must leave both live processes untouched.
        assert unrelated.poll() is None and daemon.poll() is None
        dead=subprocess.Popen(['true']);dead.wait(5)
        pidfile.write_text(str(dead.pid));wrapper()
        assert unrelated.poll() is None and daemon.poll() is None
        for _ in range(100):
            if module.owns(module.identity(daemon.pid),'storage',str(storage)):break
            time.sleep(.01)
        for bad in ('-1','not-a-pid',str(unrelated.pid)):
            pidfile.write_text(bad);wrapper()
            assert unrelated.poll() is None and daemon.poll() is None
        pidfile.write_text(str(daemon.pid))
        subprocess.run(['python3',str(helper),'record',str(pidfile),str(storage)],check=True)
        stamp=Path(str(pidfile)+'.identity')
        info=json.loads(stamp.read_text());info['start']='wrong-start';stamp.write_text(json.dumps(info))
        wrapper();assert daemon.poll() is None,'stale start identity killed daemon'
        wrong=directory/'other';wrong.mkdir();(wrong/'log').mkdir()
        (wrong/'log/efsd.pid').write_text(str(daemon.pid))
        subprocess.run(['bash',str(root/'scripts/server.sh'),'stop',str(wrong)],check=True,timeout=10)
        assert daemon.poll() is None,'wrong storage killed daemon'
        # The matching daemon dies of SIGTERM without an exit record: it is
        # gone, but the stop is not orderly (rc 4), and a stale record left
        # by an earlier incarnation cannot speak for it.
        (storage/'log/efsd.exit').write_text(f'efsd-exit 1\npid={daemon.pid}\noutcome=orderly\nrc=0\n'
                                             'put_sync=done\nreclaim_journal=done\nusage_flush=done\nmetadata_persist=done\n')
        pidfile.write_text(str(daemon.pid))
        subprocess.run(['python3',str(helper),'record',str(pidfile),str(storage)],check=True)
        out=subprocess.run(['bash',str(root/'scripts/server.sh'),'stop',str(storage)],capture_output=True,text=True,timeout=10)
        daemon.wait(5)
        assert out.returncode==4 and 'outcome unknown' in out.stdout and 'Stopped efsd' not in out.stdout,(out.returncode,out.stdout,out.stderr)
        assert daemon.returncode==-15 and not pidfile.exists() and unrelated.poll() is None
        sentinel=storage/'data/sentinel';(storage/'data').mkdir();sentinel.write_bytes(b'kept')
        def owned(mode):
            process=subprocess.Popen([str(binary),'--exit-mode',mode,'127.0.0.1:21950',str(storage)])
            pidfile.write_text(str(process.pid))
            for _ in range(100):
                if module.owns(module.identity(process.pid),'storage',str(storage)):break
                time.sleep(.01)
            subprocess.run(['python3',str(helper),'record',str(pidfile),str(storage)],check=True)
            return process
        # Orderly: rc 0 and reported as such.
        daemon=owned('orderly')
        out=subprocess.run(['bash',str(root/'scripts/server.sh'),'stop',str(storage)],capture_output=True,text=True,timeout=10)
        assert daemon.wait(5)==0 and out.returncode==0,(out.stdout,out.stderr)
        assert 'stopped, orderly (rc 0' in out.stdout and 'Stopped efsd for storage' in out.stdout
        # Forced: the process is gone, stores preserved, rc 3, never orderly.
        daemon=owned('forced')
        out=subprocess.run(['python3',str(helper),'stop-file',str(pidfile),str(storage)],capture_output=True,text=True,timeout=10)
        assert daemon.wait(5)==3 and out.returncode==3,(out.stdout,out.stderr)
        assert 'stopped, forced, stores preserved' in out.stdout and 'phase reclaim' in out.stdout
        assert 'reclaim_journal stuck' in out.stdout and not pidfile.exists()
        assert sentinel.read_bytes()==b'kept'
        daemon=owned('forced')
        out=subprocess.run(['bash',str(root/'scripts/server.sh'),'stop',str(storage)],capture_output=True,text=True,timeout=10)
        assert daemon.wait(5)==3 and out.returncode==3 and 'Stopped efsd' not in out.stdout,(out.stdout,out.stderr)
        assert 'without an orderly shutdown (rc 3); stores preserved' in out.stderr
        # A restart over a daemon that stops forced starts nothing and says so.
        daemon=owned('forced')
        out=subprocess.run(['bash',str(root/'scripts/server.sh'),'127.0.0.1:21951',str(storage)],capture_output=True,text=True,timeout=10)
        assert daemon.wait(5)==3 and out.returncode==3,(out.stdout,out.stderr)
        assert 'did not stop orderly (rc 3); stores preserved, nothing started' in out.stderr
        assert 'efsd started' not in out.stdout and not pidfile.exists() and sentinel.read_bytes()==b'kept'
        print('server wrapper: orderly rc 0; forced rc 3 "stopped, forced, stores preserved"; unknown rc 4; restart over a forced stop refused PASS')
        perf_binary=directory/'perf'
        subprocess.run(['cc',str(source),'-o',str(perf_binary)],check=True)
        output=directory/'efsd.data';perf_pid=directory/'perf.pid'
        recorder=subprocess.Popen([str(perf_binary),'record','-p',str(unrelated.pid),'-o',str(output)])
        try:
            perf_pid.write_text(str(recorder.pid))
            subprocess.run(['python3',str(helper),'record-perf',str(perf_pid),str(output)],check=True)
            subprocess.run(['python3',str(helper),'stop-perf',str(perf_pid),str(directory/'wrong.data')],check=True)
            assert recorder.poll() is None,'wrong output killed recorder'
            perf_pid.write_text(str(unrelated.pid))
            subprocess.run(['python3',str(helper),'stop-perf',str(perf_pid),str(output)],check=True)
            assert unrelated.poll() is None,'unrelated PID killed by perf cleanup'
            perf_pid.write_text(str(recorder.pid))
            subprocess.run(['python3',str(helper),'record-perf',str(perf_pid),str(output)],check=True)
            subprocess.run(['python3',str(helper),'stop-perf',str(perf_pid),str(output)],check=True)
            recorder.wait(5);assert recorder.returncode==-2
            print('perf wrapper: unrelated/wrong-output processes retained; owned recorder flushed with SIGINT PASS')
        finally:
            if recorder.poll() is None:recorder.terminate();recorder.wait(5)
        print('server wrapper: invalid/reused/wrong-storage/stale-start PIDs retained; matching daemon gracefully stopped PASS')
    finally:
        for proc in (unrelated,daemon):
            if proc.poll() is None:proc.terminate();proc.wait(5)
    # K630: server.sh is its terminal's first program (script -qec, screen -dm, ssh -t): the terminal ends with the
    # script, and the daemon it started must not get SIGHUP. The recorded PID, stop and the exit file must stay right.
    tree=directory/'tree';(tree/'scripts').mkdir(parents=True)
    for f in ('server.sh','server_processes.py'):
        (tree/'scripts'/f).write_bytes((root/'scripts'/f).read_bytes())
    (directory/'orderly.c').write_text(FAKE.replace('mode="none"','mode="orderly"'))  # server.sh appends nothing before the storage
    subprocess.run(['cc',str(directory/'orderly.c'),'-o',str(tree/'efsd')],check=True)
    hup=directory/'hup';(hup/'mdraft').mkdir(parents=True);(hup/'mdraft/identity.bin').touch()
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
    addr=f'127.0.0.1:{port}'
    pid,master=pty.fork()
    if pid==0:
        os.execvp('bash',['bash',str(tree/'scripts/server.sh'),addr,str(hup)])
    output=b''
    try:
        while True:
            chunk=os.read(master,4096)
            if not chunk:break
            output+=chunk
    except OSError:pass  # Linux: EIO once the slave side is gone
    _,status=os.waitpid(pid,0);os.close(master)
    assert status==0 and b'efsd started' in output,(status,output)
    started=int((hup/'log/efsd.pid').read_text())
    try:
        time.sleep(1)
        assert module.identity(started) is not None and Path(str(hup/'log/efsd.pid')+'.identity').exists(),'efsd died with its terminal'
        out=subprocess.run(['bash',str(tree/'scripts/server.sh'),'stop',str(hup)],capture_output=True,text=True,timeout=30)
        assert out.returncode==0 and 'stopped, orderly (rc 0' in out.stdout,(out.returncode,out.stdout,out.stderr)
        assert not (hup/'log/efsd.pid').exists() and (hup/'log/efsd.exit').exists()
        print('server wrapper: daemon survives its terminal; stop orderly PASS')
        # A daemon that exits at once still makes the start fail and say so.
        (directory/'fail.c').write_text('int main(void){return 1;}')
        subprocess.run(['cc',str(directory/'fail.c'),'-o',str(tree/'efsd')],check=True)
        out=subprocess.run(['bash',str(tree/'scripts/server.sh'),addr,str(hup)],capture_output=True,text=True,timeout=30,stdin=subprocess.DEVNULL)
        assert out.returncode!=0 and 'efsd did not stay up' in out.stdout and 'efsd started' not in out.stdout,(out.returncode,out.stdout,out.stderr)
        print('server wrapper: a daemon that exits at once fails the start PASS')
    finally:
        try:os.kill(started,9)
        except ProcessLookupError:pass
# Real launch coverage lives outside TemporaryDirectory so a failed retirement
# preserves its owned stores/logs rather than removing a live daemon's root.
subprocess.run(['python3',str(root/'tests/live/server_wrapper_start.py')],check=True,timeout=360)
