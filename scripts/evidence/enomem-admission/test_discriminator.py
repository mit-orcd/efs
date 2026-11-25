#!/usr/bin/env python3
from pathlib import Path
import hashlib,json,os,subprocess,sys,tempfile,shlex
from discriminator import instrument,classify
root=Path(__file__).resolve().parents[3];here=Path(__file__).resolve().parent
w=(root/'src/client/efs_fuse/write.c').read_text();a=(root/'src/client/efs_fuse/append.c').read_text()
w1,a1=instrument(w,a)
assert w1.count('diagnostic_reserve(bytes, chunks * EFS_DCACHE_ENTRY_BUDGET, ')==5
assert w1.count('return -ENOMEM;')==w.count('return -ENOMEM;')
try:instrument(w,a.replace('if (rc == EFS_OK || rc == EFS_ERR_NOMEM || rc == EFS_ERR_DRAIN_BUDGET) {','if (0) {'));raise AssertionError('drift accepted')
except ValueError:pass
# Execute all 28 actual-owner controls with the transformed admission/pressure
# functions; only storage, clock and TLS allocation adapters are simulated.
runner=(here.parent/'enomem-branches/run.py').read_text()
runner=runner.replace("'''+fn('pressure_flush_locked')", "'''+ '#define EFS_ENOMEM_DIAGNOSTIC_IMPLEMENTATION\\n#include \\\"terminal.h\\\"\\n' +fn('diagnostic_reserve')+fn('pressure_flush_locked')")
runner=runner.replace("+fn('fuse_write_admit')", "+fn('diagnostic_admit_inner')+fn('fuse_write_admit')")
runner=runner.replace('cleanup(0);\n}', 'cleanup(0);enomem_dump(stdout,1);\n}')
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp)/'combined.c';p.write_text(a1+'\n'+w1)
    env=dict(os.environ,PRESSURE_WAIT_SOURCE=str(p),EXTRA_CFLAGS=os.environ.get('EXTRA_CFLAGS','')+' -I'+shlex.quote(str(here)))
    boot='exec(compile('+repr(runner)+',"diagnostic-owner","exec"),{"__file__":'+repr(str(here.parent/'enomem-branches/run.py'))+'})'
    result=subprocess.run([sys.executable,'-c',boot,*sys.argv[1:]],capture_output=True,text=True,env=env,timeout=30)
    if result.returncode:raise AssertionError(result.stderr)
    capture=[];complete=0;stages=set()
    for line in result.stdout.splitlines():
        if not line.startswith('{'):continue
        row=json.loads(line)
        if row.get('type') not in ('enomem','summary'):continue
        capture.append(line)
        if row['type']=='summary':
            parsed=classify('\n'.join(capture));assert parsed['complete'],capture
            stages.update(r['stage'] for r in parsed['events']);complete+=1;capture=[]
    assert complete==28 and stages=={1,2,3}
    owner_identity=json.loads(result.stdout.splitlines()[-1])
    # Concurrent producers: BUSY flood cannot occupy ENOMEM slots; IDs and
    # per-call sizes survive concurrency. Saturation and unfinished calls fail.
    c=r'''
#define EFS_ENOMEM_DIAGNOSTIC_IMPLEMENTATION
#include "terminal.h"
#include <pthread.h>
#include <stdlib.h>
#include <assert.h>
static void *worker(void *arg){
 for(unsigned i=0;i<2000;i++){
  struct enomem_context c;enomem_begin(&c,(uint64_t)arg);
  assert(enomem_end(&c,-EAGAIN)==-EAGAIN);
 }
 struct enomem_context c;enomem_begin(&c,(uint64_t)arg);
 enomem_pressure(3,(uint64_t)arg+100, -2);enomem_end(&c,-ENOMEM);
 return NULL;
}
int main(int argc,char **argv){
 assert(argc==2);pthread_t t[8];
 for(uint64_t i=0;i<8;i++)assert(!pthread_create(&t[i],NULL,worker,(void *)(i+1)));
 for(unsigned i=0;i<8;i++)assert(!pthread_join(t[i],NULL));
 if(atoi(argv[1])==1)for(unsigned i=0;i<1100;i++){
  struct enomem_context c;enomem_begin(&c,7);enomem_pressure(2,42,-2);enomem_end(&c,-ENOMEM);
 }
 struct enomem_context pending;
 if(atoi(argv[1])==2)enomem_begin(&pending,4);
 enomem_dump(stdout,atoi(argv[1])!=3);
}
'''
    p=Path(tmp)/'capture.c';p.write_text(c);exe=p.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(here),str(p),'-o',str(exe)],check=True,timeout=15)
    good=''
    for mode in range(4):
        out=subprocess.check_output([str(exe),str(mode)],text=True,timeout=5)
        parsed=classify(out)
        assert parsed['complete']==(mode==0)
        if mode==0:
            good=out;assert len(parsed['events'])==8
            assert {r['size'] for r in parsed['events']}==set(range(1,9))
            assert all(r['ino']==r['size']+100 for r in parsed['events'])
        if mode==1:assert json.loads(out.splitlines()[-1])['dropped']==84
    assert not classify('')['complete']
    assert not classify('\n'.join(good.splitlines()[:-1]))['complete']
    assert not classify(good+good)['complete']
    for field,value in [('cause',-3),('stage',99),('request',True),('extra',1)]:
        rows=[json.loads(line) for line in good.splitlines()];rows[0][field]=value
        assert not classify('\n'.join(json.dumps(r) for r in rows))['complete']
    rows=[json.loads(line) for line in good.splitlines()];rows[-1]['other_errors']=999999
    assert not classify('\n'.join(json.dumps(r) for r in rows))['complete']
    print(json.dumps({'owner_fixture':owner_identity,'concurrent_c_sha256':hashlib.sha256(c.encode()).hexdigest(),'concurrent_binary_sha256':hashlib.sha256(exe.read_bytes()).hexdigest()},sort_keys=True))
print('PASS: transformed actual-owner 28 cases; 16000 BUSY then 8 concurrent terminal records; overflow84, unfinished, unjoined, absent, truncated and duplicate captures refused')
