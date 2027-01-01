from config import *
from device import Device
index=hosts.index(host)
slot=Path('/data1/0%d'%(index+4))
directory=slot/'astra2-f3-20261231'/R.name
client='fcstor003'
def disk():
    assert slot.resolve()==slot and slot.is_mount() and os.access(slot,os.W_OK),slot
    s=os.statvfs(slot)
    assert s.f_bavail*s.f_frsize > 128*2**30,slot
def listener():
    return sp.check_output(['ss','-Hltn','sport = :'+ep[index].split(':')[1]]).strip()
def storage(nn):
    global slot,directory
    assert nn in {index+4,9}
    slot=Path('/data1/%02d'%nn)
    disk()
    directory=slot/'astra2-f3-20261231'/R.name
    parent=directory.parent
    assert parent.resolve()==parent
    if nn==9:parent.mkdir(mode=0o700,exist_ok=True)
    assert parent.is_dir() and parent.stat().st_uid==os.getuid() and os.access(parent,os.W_OK)
def work():
    checkdev()
    for nn in sorted(set(placements[tag].get(host,index+4) for tag in legs)):
        storage(nn)
        directory.mkdir(mode=0o700)
    if not after:assert not listener()
    announce('ready')
    for tag in legs:
        wait_until(lambda:has(client,'start-'+tag) or has(client,'failed'), 4200,tag)
        if has(client,'failed'):return
        if index:
            wait_until(lambda:has(hosts[0],'seed-'+tag),180,tag,[hosts[0],client])
        choose(tag)
        checkdev();storage(placements[tag].get(host,index+4))
        assert not listener()
        folder=Path.cwd()/tag
        folder.mkdir()
        store=directory/tag
        store.mkdir(mode=0o700)
        assert store.resolve()==store and store.stat().st_uid==os.getuid() and os.access(store,os.W_OK),store
        tr=tag.split('-')[1]
        B=binary(tag)
        verify_build(tag)
        env=dict(os.environ,EFS_STORE_ROOT=str(store),TMPDIR=str(folder),EFS_TRANSPORT=tr,EFS_RDMA_DEV='mlx5_2')
        if settings.get('EFS_T1_NO_PROFILE'):env['EFS_T1_NO_PROFILE']='1'
        cmd=[str(B/'efsd'),'--discovery-port','0','--quota','64G']
        n=writers.get(tag,{}).get(host)
        if n!=None:
            assert n in (0,2,4,8,12,16,24,32,48,64)
            cmd+=['--writers',str(n)]
        if not index:
            init=cmd+['--init-cluster',ep[0],str(store)]
            print(tag,init,flush=True)
            with (folder/'init.log').open('xb') as f:sp.run(init,env=env,stdout=f,stderr=f,timeout=120,check=True)
            cmd+=[ep[0],str(store)]
        else:
            cmd+=['--join',ep[0],'--listen',ep[index],str(store)]
        print('start',time.time(),tag,cmd,tr,flush=True)
        with (folder/'member.log').open('xb') as f:
            p=sp.Popen(cmd,env=env,stdout=f,stderr=f,stdin=sp.DEVNULL,cwd=folder)
        monitor=None
        try:
            (folder/'member.pid').write_text(str(p.pid))
            def alive():
                if p.poll() is not None:raise RuntimeError('early exit '+str(p.returncode))
                return True
            if not index:
                wait_until(lambda:alive() and listener(),100,'seed-listener',[client])
                announce('seed-'+tag)
            def formed():
                alive()
                with (folder/'member.log').open('rb') as f:
                    data=f.read(1024*1024)
                return b'raft-host: formed:' in data and b'quota=68719476736' in data and b'direct_io=on' in data and (b'transport rdma: rdma on mlx5_2' if tr=='rdma' else b'transport tcp') in data
            wait_until(formed,240,'formation',[client])
            monitor=Device(slot,p,folder)
            announce('formed-'+tag)
            wait_until(lambda:alive() and (has(client,'stop-'+tag) or has(client,'failed')),7200,'owned shutdown')
        finally:
            if monitor:monitor.stop.set()
            if p.poll() is None:p.terminate()
            result=p.wait(timeout=180)
            if monitor:monitor.finish()
            print('stopped',tag,time.time(),p.pid,result,flush=True)
            (folder/'member.exit').write_text(str(result))
            assert result==0 and not listener()
            with (folder/'member.log').open('rb') as f:
                f.seek(max(0,os.fstat(f.fileno()).st_size-16384))
                assert b'shutdown: outcome=orderly rc=0' in f.read()
            announce('stopped-'+tag)
        if has(client,'failed'):return
try:
    work()
except BaseException:
    announce('failed')
    raise
announce('done')
