"""Exact-kernel root control for shared/unshared stopped descriptor tables."""
import ctypes,json,os,signal,subprocess,sys,time
from pathlib import Path
from frozen_files import compare_files,FrozenTables
from linux_backend import inventory,process_identity
from readiness import check,Refused

def main(root,source):
    root=Path(root);root.mkdir(mode=0o700)
    check(os.geteuid()==0,'root control required')
    subprocess.run(['/usr/bin/gcc','-pthread','-O2',source,'-o',str(root/'fixture')],check=True,timeout=10)
    child=subprocess.Popen([str(root/'fixture'),str(root/'data')],stdout=subprocess.PIPE,text=True)
    pid=child.pid;live=None
    try:
        pid,shared,separate,live,error=map(int,child.stdout.readline().split())
        check(pid==child.pid and error==0,'fixture threads/unshare')
        check(os.WIFSTOPPED(os.waitpid(pid,os.WUNTRACED)[1]),'fixture group stop')
        tids={pid,shared,separate}
        frozen={tid:Path('/proc',str(tid),'stat').read_text().rsplit(')',1)[1].split()[19] for tid in tids}
        check(compare_files(pid,shared)==0 and compare_files(pid,separate)!=0,'kernel shared/unshared control')
        host=process_identity(Path('/proc'),1);host={k:host[k] for k in ('boot_id','pid_namespace')}
        def scan(tasks=None):
            for attempt in range(3):
                row=inventory(root,expected_host=host,frozen_tasks=tasks)
                if row['complete']:return row
            raise Refused(str(row['errors']))
        blocked=scan(frozen)
        check(not blocked['frozen_descriptor_tables'],'live outside table sharer allowed reuse')
        os.kill(live,signal.SIGKILL);os.kill(pid,signal.SIGCONT)
        check(os.WIFSTOPPED(os.waitpid(pid,os.WUNTRACED)[1]),'reaped outside sharer group stop')
        live=None
        full=scan();reused=scan(frozen)
        check(reused['frozen_descriptor_tables'].get(shared)==pid and separate not in reused['frozen_descriptor_tables'],'actual frozen reuse denominator')
        normalize=lambda rows:sorted(json.dumps(r,sort_keys=True) for r in rows)
        check(normalize(full['references'])==normalize(reused['references']),'full/reused reference equivalence')
        plan=FrozenTables({pid:pid,shared:pid,separate:pid},frozen)
        os.kill(pid,signal.SIGCONT)
        libc=ctypes.CDLL(None,use_errno=True)
        check(libc.syscall(131,pid,shared,signal.SIGUSR1)==0,'arm64 tgkill')
        end=time.monotonic()+2
        while compare_files(pid,shared)==0:
            check(time.monotonic()<end,'unshare control deadline');time.sleep(.01)
        os.kill(pid,signal.SIGSTOP);check(os.WIFSTOPPED(os.waitpid(pid,os.WUNTRACED)[1]),'changed group stop')
        try:plan.verify()
        except Refused:pass
        else:raise Refused('changed table relation accepted')
        result=dict(verdict='PASS',pid=pid,shared_tid=shared,separate_tid=separate,full_reference_count=len(full['references']),reused_tables=reused['frozen_descriptor_tables'],kernel=os.uname().release)
        (root/'result.json').write_text(json.dumps(result));print(json.dumps(result))
    finally:
        if live is not None:
            try:os.kill(live,signal.SIGKILL)
            except ProcessLookupError:pass
        child.kill();child.wait(timeout=5)
        try:compare_files(pid,shared)
        except OSError:pass
        else:raise Refused('exited task comparison accepted')
if __name__=='__main__':main(*sys.argv[1:])
