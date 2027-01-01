from pathlib import Path
import os,time,socket,subprocess as sp,sys,re,traceback,signal,json
from settings import name,build,legs,reps,mixed,settings,writers,placements,after,builds
R=Path.home()/'orcd/scratch/efs'/name
B=R.parent/build
host=socket.gethostname().split('.')[0].split('-')[0]
hosts=['fcstor007','fcstor008','fcstor005']
ep=['10.1.223.61:26351','10.1.223.62:26352','10.1.223.59:26353']

def choose(tag):
    net='172.16.223.' if tag.endswith('-ib') else '10.1.223.'
    ep[:]=[net+end for end in ['61:26351','62:26352','59:26353']]
    last={'fcstor003':'57','fcstor007':'61','fcstor008':'62','fcstor005':'59'}[host]
    assert ' '+net+last+'/' in sp.check_output(['ip','-4','-o','addr','show'],text=True)
    if host=='fcstor003':
        route=sp.check_output(['ip','-4','route','get',net+'61'],text=True)
        print('route',tag,route,flush=True)
        assert ('dev ibs1f0 ' if tag.endswith('-ib') else 'dev ens10f0np0 ') in route
def binary(tag):
    return R.parent/builds.get(tag,build)
def verify_build(tag):
    path=binary(tag)
    sp.run(['sha256sum','-c','binary.sha256'],cwd=path,check=True)

assert Path.home()==Path('/home/erbmi1') and os.geteuid()!=0
assert Path.cwd()==(R/host).resolve() and R.stat().st_uid==os.getuid()
assert not [k for k in os.environ if k.startswith('EFS_')]
def announce(event):
    print('MARK',time.time(),host,event,flush=True)
    with (R/(host+'.steps')).open('a') as f:print(event,file=f,flush=True)
def has(source,event):
    return event in (R/(source+'.steps')).read_text().splitlines()
def wait_until(ready,timeout,name,watch=()):
    t0=time.monotonic()
    while not ready():
        if any(has(h,'failed') for h in watch):raise RuntimeError('peer failure '+name)
        if time.monotonic()>t0+timeout:raise TimeoutError(name)
        time.sleep(.5)
def checkdev():
    assert 'ACTIVE' in Path('/sys/class/infiniband/mlx5_2/ports/1/state').read_text()
def stop_signal(*_):
    raise InterruptedError()
for sig in (signal.SIGTERM,signal.SIGHUP):signal.signal(sig,stop_signal)
