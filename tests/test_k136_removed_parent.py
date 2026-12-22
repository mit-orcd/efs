#!/usr/bin/env python3
"""Live K136: remove a HASHED parent while a captured CREATE is held.
Two separate mounts avoid one kernel directory mutex serializing the race.
FIFO hold and inotify readiness introduce no timer sleeps. Workdir retained
on both PASS/FAIL; prune only through the approved owned-tree cleanup method.
"""
import ctypes,errno,os,selectors,sys,tempfile,threading,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import k33_daemons as k
if not k.fuse_ok():
    print('K136 removed parent: NOTRUN (FUSE unavailable)');raise SystemExit(0)
work=Path(tempfile.mkdtemp(prefix='efs-u2-parent-',dir=os.environ.get('TMPDIR')))
gate=work/'captured.fifo'
env=dict(os.environ,EFS_TRANSPORT='tcp',EFS_FAULT_DIR_SPREAD_MIN='4',
         EFS_FAULT_CREATE_HOLD_PROPOSE_FILE=str(gate))
c=k.Cluster(work,'c',(1,2,3),env);watch=-1;worker=None;remover=None;result={}
def release():
    if gate.exists():
        fd=os.open(gate,os.O_RDWR|os.O_NONBLOCK)
        gate.unlink();os.close(fd)
def operation(fn):
    try:fn();result['success']=True
    except OSError as e:result['errno']=e.errno
try:
    for node in (1,2,3):c.start(node,join=None if node==1 else 1,quota='8G')
    c.wait_voters((1,2,3),lambda n,v:v=={0:(1,7),2:(1,7)})
    k.place_leaders(c,1,groups=(0,2),timeout=15)
    m=k.Mount(c,1,'create');check=k.Mount(c,2,'remove')
    d=m.path/'parent';d.mkdir()
    for i in range(16):(d/f'seed{i}').write_bytes(b'x')
    target=None
    for i in range(64):
        candidate=d/f'lane{i}'
        candidate.write_bytes(b'x')
        foreign=(candidate.stat().st_ino&1)!=(d.stat().st_ino&1)
        candidate.unlink()
        if foreign:target=candidate;break
    assert target is not None,'no established foreign HASHED lane reached'
    # Reusing the name would replay the client's retained create and never reach
    # the host; and while the directory is SPLITTING every create takes the
    # transaction path, which has no hold. So create fresh names of the used
    # lane one at a time, removing each, until a create blocks at the hold.
    def fnv_lane(name):
        h=2166136261
        for b in name.encode():h=((h^b)*16777619)&0xffffffff
        return h%64
    want=fnv_lane(target.name)
    names=[n for n in (f'again{j}' for j in range(1<<14)) if fnv_lane(n)==want]
    cur={}
    for child in d.iterdir():child.unlink()
    assert not list(d.iterdir()),'fixture must be empty before capture'
    parent_ino=d.stat().st_ino
    libc=ctypes.CDLL(None,use_errno=True)
    watch=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
    assert watch>=0,('inotify_init1',ctypes.get_errno())
    assert libc.inotify_add_watch(watch,os.fsencode(c.dir),2|8)>=0
    os.mkfifo(gate)
    released=threading.Event()
    def create():
        for n in names:
            cur['p']=p=d/n
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
            if released.is_set():return
            p.unlink()
        return   # no create reached the hold: the main thread reports NOTRUN
    worker=threading.Thread(target=operation,args=(create,),daemon=True);worker.start()
    token='host-fault: EFS_FAULT_CREATE_HOLD_PROPOSE_FILE held'
    deadline=time.monotonic()+30
    with selectors.DefaultSelector() as events:
        events.register(watch,selectors.EVENT_READ)
        while not any(token in c.last_run(n) for n in (1,2,3)):
            if not worker.is_alive():   # the create loop ended without a hold: the precondition, not a result
                print('K136 removed parent: NOTRUN (no CREATE reached the hold: the create worker ended without a hold; nothing was tested)')
                raise SystemExit(0)
            remaining=deadline-time.monotonic()
            assert remaining>0,'captured CREATE never reached the hold'
            events.select(min(remaining,1.0))
            try:os.read(watch,65536)
            except BlockingIOError:pass
    # The held entry has captured its parent but is not in the lane's log.
    removed={}
    def remove():
        try:(check.path/'parent').rmdir();removed['done']=True
        except OSError as e:removed['errno']=e.errno
    remover=threading.Thread(target=remove,daemon=True);remover.start();remover.join(30)
    assert not remover.is_alive() and removed=={'done':True},('rmdir failed',removed)
    target=cur['p'];released.set();release();worker.join(30)
    assert not worker.is_alive(),'held CREATE did not finish after release'
    assert result.get('errno') in (errno.ENOENT,errno.ESTALE),('late CREATE succeeded or unexpected refusal',result)
    assert not (check.path/'parent').exists(),'removed parent reappeared'
    # ENOENT alone is insufficient: a buggy apply can commit an orphan and
    # then fail the handler's parent-based lookup. That is a failed gate.
    orphan=f'create committed but lookup missed parent={parent_ino} name={target.name} '
    assert not any(orphan in c.last_run(n) for n in (1,2,3)),'late CREATE committed an unreachable child'
    m.close();check.close()
    k.assert_replicas_identical(c)
    print('K136 removed parent: PASS (late captured CREATE refused; equal-index replicas identical)')
finally:
    release()
    if watch>=0:os.close(watch)
    if worker is not None and worker.is_alive():worker.join(5)
    if remover is not None and remover.is_alive():remover.join(5)
    c.stop_all()
    print('retained owned fixture',work)
