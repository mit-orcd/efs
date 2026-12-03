"""K122 mounted final-close recovery. Run with make k122-retained-check."""
from pathlib import Path
import errno, os, re, subprocess, sys, tempfile, threading, time
root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tests'))
import k33_daemons as k
import test_k122_late_report as late

mode = os.environ['K122_RETAINED_CASE']
assert mode in ('unlink-before', 'unlink-after', 'late-live', 'late-dead', 'cleanup-failure', 'free'), mode
late_replay = mode.startswith('late-')
after_close = mode != 'unlink-before'
work=Path(tempfile.mkdtemp(prefix='efs-k122-unlinked-'))
layout=late.layout(work)
hold=work/'hold'
fifo=work/'report'
os.mkfifo(fifo)
control=os.open(fifo,os.O_RDWR|os.O_NONBLOCK)
env=dict(os.environ,EFS_DCACHE_TRACE='1',EFS_OPID_TRACE='1')
cluster=k.Cluster(work,'cluster',(1,2,3),env)
worker = None
fd = second_fd = None
join_until = None
if mode == 'free':
    k.FUSE = root / 'tests/faults/fullwait-client'
try:
    for node in (1,2,3):
        faults = {'EFS_FAULT_HOLD_REQUEST_FILE': str(hold)}
        if late_replay:
            faults['EFS_FAULT_GC_DISABLE'] = '1'
        cluster.start(node, join=None if node==1 else 1, extra_env=faults if node==3 else None)
    cluster.wait_voters((1,2,3),lambda i,v:v=={0:(1,7),2:(1,7)})
    k.place_leaders(cluster,3,groups=(0,2),timeout=15)
    a=k.Mount(cluster,1,'owner',env=env,extra_args=('-d',))
    path=a.path/'removed'
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_EXCL,0o600)
    ino=os.fstat(fd).st_ino
    hold.write_text(f"{layout['report']} -1 0 {fifo}\n")
    assert os.pwrite(fd,b'A'*late.CS,0)==late.CS
    if not after_close:
        os.unlink(path)
        assert os.fstat(fd).st_nlink==0 and not path.exists()
    result=[]
    def close(owned_fd):
        try: os.close(owned_fd);result.append(0)
        except OSError as exc: result.append(exc.errno)
    worker = threading.Thread(target=close, args=(fd,), daemon=True)
    worker.start()
    fd = None  # the issuing thread now owns this description
    cluster.wait_log(3,f"EFS_FAULT_HOLD_REQUEST_FILE holds type={layout['report']}",timeout=40)
    join_until = time.monotonic() + 40
    if mode == 'cleanup-failure':
        assert worker.is_alive() and control is not None
        raise AssertionError('controlled failure while the final close REPORT is held')
    worker.join(max(0, join_until - time.monotonic()))
    assert not worker.is_alive() and result==[errno.EIO],result
    a.wait_log(rf'release retains unknown FLUSH ino={ino} ',timeout=8)
    if mode == 'free':
        retained_offset = a.logp.stat().st_size
    print('retained unknown publication after unlink',ino,result,flush=True)
    if late_replay:
        # Keep the original request held. The voluntary CLOSE is finished, so
        # only an actual reclaim callback can issue the second held REPORT.
        second=work/'second-report'
        os.mkfifo(second)
        second_fd=os.open(second,os.O_RDWR|os.O_NONBLOCK)
        mark=len(cluster.log(3))
        hold.write_text(f"{layout['report']} -1 0 {second}\n")
        os.unlink(path)
        assert not path.exists()
        a.wait_log(rf'delegation observe ino={ino} rev=\d+ phase=3 owner=1 open=0 close=1',timeout=8)
        end=time.monotonic()+8
        while f"EFS_FAULT_HOLD_REQUEST_FILE holds type={layout['report']}" not in cluster.log(3)[mark:]:
            assert time.monotonic()<end,'reclaim callback did not send a REPORT before process death'
            time.sleep(.01)
        def has(member, kind):
            for group in (0, 2):
                rows = k.kv_digest(cluster, member, group, kind)
                assert not rows['more']
                if any(bytes.fromhex(key)[3:11] == ino.to_bytes(8,'big') for key,_ in rows['listed']):
                    return True
            return False
        assert not has(3, 2) and has(3, 22), 'physical unlink and pending reap must both be visible'
        print('inode absent, exact reap marker present before transfer', ino, flush=True)
        k.place_leaders(cluster, 2, groups=(0,2), timeout=15)
        deadline = time.monotonic()+30
        while has(2,22):
            assert time.monotonic()<deadline, 'new leader did not finish the pending reap'
            time.sleep(.05)
        assert not has(2,2)
        print('same FileID absent and first observed marker consumed before late dispatch',ino,flush=True)
        if mode == 'late-dead':
            a.p.kill()
            assert a.p.wait(timeout=8) == -9
            a.close()
            assert not os.path.ismount(a.path)
            k.attest_exited_mount(cluster,a,member=2)
            print('dead owner fenced and explicitly attested before releasing late requests',flush=True)
        hold.unlink(missing_ok=True)
        close_fd, second_fd = second_fd, None
        os.close(close_fd)
        close_fd, control = control, None
        os.close(close_fd)
        deadline=time.monotonic()+8
        while cluster.log(3)[mark:].count(f"EFS_FAULT_HOLD_REQUEST_FILE dispatched type={layout['report']}") < 2:
            assert time.monotonic()<deadline, 'did not dispatch both held requests after REAP_DONE'
            time.sleep(.05)
        b=k.Mount(cluster,2,'peer')
        fresh=b.path/'removed'
        assert not fresh.exists()
        with fresh.open('xb') as f:
            assert os.fstat(f.fileno()).st_ino != ino
            assert f.write(b'new file after physical reap') == len(b'new file after physical reap')
            f.flush()
            os.fsync(f.fileno())
        assert fresh.read_bytes()==b'new file after physical reap'
        assert not has(2,2), 'late REPORT resurrected the old inode'
        if mode == 'late-live':
            a.wait_log(rf'delegation observe ino={ino} rev=\d+ phase=0 owner=0 open=0 close=1',timeout=8)
            assert a.p.poll() is None
            stopped=subprocess.run([str(k.FUSE),'--stop',str(a.path)],timeout=65)
            assert stopped.returncode==0
            a.close()
            assert a.p.returncode==0
        print('both delayed requests dispatched, fresh inode and every byte verified',flush=True)
    else:
        if after_close:
            os.unlink(path)
            assert not path.exists()
            print('same owner unlinked after retained last close',ino,flush=True)
        hold.unlink(missing_ok=True)
        close_fd, control = control, None
        os.close(close_fd)
        cluster.wait_log(3,f"EFS_FAULT_HOLD_REQUEST_FILE dispatched type={layout['report']}",timeout=8)
        deadline=time.monotonic()+30
        while True:
            keys=[]
            for g in (0,2):
                rows=k.kv_digest(cluster,3,g,2)
                assert not rows['more']
                keys.extend(bytes.fromhex(k)[3:11] for k,_ in rows['listed'])
            if ino.to_bytes(8,'big') not in keys:
                break
            assert time.monotonic()<deadline,'inode not reclaimed after last guarded CLOSE'
            time.sleep(.05)
        print('inode deletion witnessed before stop',ino,flush=True)
        # Only the existing callback/watch loop can release this local authority.
        # There is no peer open of the vanished inode and stop is still outstanding.
        spontaneous=rf'delegation observe ino={ino} rev=\d+ phase=0 owner=0 open=0 close=1'
        a.wait_log(spontaneous,timeout=8)
        if mode == 'free':
            marker = re.compile(rb'reclaim: freed local delegation ino=%d gen=1\b' % ino)
            until = time.monotonic() + 8 * k.SLOW
            with a.logp.open('rb') as owner_log:
                while True:
                    owner_log.seek(retained_offset)
                    match = marker.search(owner_log.read())
                    if match:
                        print('retained-close log offset', retained_offset,
                              'local free offset', retained_offset + match.start(), flush=True)
                        break
                    assert time.monotonic() < until, 'no local free after retained close'
                    time.sleep(.05)
        assert a.p.poll() is None
        print('owner completed surrender while mount remained live',ino,flush=True)
        b=k.Mount(cluster,2,'peer')
        assert not (b.path/'removed').exists()
        t=time.monotonic()
        stopped=subprocess.run([str(k.FUSE),'--stop',str(a.path)],text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=65)
        print('stop result',stopped.returncode,time.monotonic()-t,stopped.stdout,flush=True)
        assert stopped.returncode==0
        a.close()
        assert a.p.returncode==0 and 'UNMOUNT DATA LOSS' not in a.text(),a.text()[-3000:]
        print('unlinked owner exited cleanly',ino,flush=True)
finally:
    primary = sys.exc_info()[1]
    cleanup_errors = []
    def retire(action, *args):
        try:
            action(*args)
        except BaseException as exc:
            cleanup_errors.append((action.__name__, repr(exc)))
    retire(hold.unlink, True)
    for fifo_fd in (second_fd, control):
        if fifo_fd is not None:
            retire(os.close, fifo_fd)
    retire(cluster.stop_all)
    if fd is not None:
        retire(os.close, fd)
    if worker is not None and worker.ident is not None:
        if join_until is None:
            join_until = time.monotonic() + 5
        retire(worker.join, max(0, join_until - time.monotonic()))
        if worker.is_alive():
            cleanup_errors.append(('join', 'the close thread is still running'))
    print('retained fixture', work, 'live worker', bool(worker and worker.is_alive()),
          'members', sorted(cluster.procs), 'cleanup errors', cleanup_errors)
    if cleanup_errors and primary is None:
        raise AssertionError(cleanup_errors)
