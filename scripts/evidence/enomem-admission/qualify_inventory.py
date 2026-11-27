#!/usr/bin/env python3
"""Root-only inventory qualification in a disposable, admitted Linux VM.

Creates only fresh /tmp fixtures. A direct child makes a private mount namespace,
opens a bind-mounted synthetic file, lazily detaches that private bind for the
negative control, then exits. No EFS workload, service or preserved store access.
"""
import ctypes,json,mmap,os,signal,tempfile,threading
from pathlib import Path
from linux_backend import inventory
from readiness import check


def main():
    check(os.geteuid()==0,'root required in isolated qualification VM')
    host={'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
          'pid_namespace':os.readlink('/proc/1/ns/pid')}
    results={}
    with tempfile.TemporaryDirectory(prefix='efs-inventory-control-') as tmp:
        base=Path(tmp);owner=base/'owner';owner.mkdir();alias=base/'alias';alias.mkdir()
        (owner/'payload').write_text('synthetic qualification fixture\n')
        def scan():return inventory(owner,expected_host=host)
        clean=scan()
        check(clean['closure_proved'] and not clean['references'] and not clean['mounts'],str(clean['errors']))
        results['clean_global_inventory']='PASS'
        with (owner/'payload').open() as held:
            proof=scan()
            check(proof['closure_proved'] and any(r['pid']==os.getpid() and r['descriptor']==held.fileno() for r in proof['references']),'open owner file missed')
        results['open_owner_file_blocks_retirement']='PASS'
        # A mapping retains its file after close(fd), including after unlink.
        mapped_path=owner/'mapped';mapped_path.write_bytes(b'x'*4096)
        fd=os.open(mapped_path,os.O_RDONLY)
        mapping=mmap.mmap(fd,4096,access=mmap.ACCESS_READ);os.close(fd)
        try:
            for deleted in (False,True):
                if deleted:mapped_path.unlink()
                proof=scan()
                check(proof['closure_proved'] and any(r['pid']==os.getpid() and r['kind']=='map_files' for r in proof['references']),
                      'closed-fd mapping missed: '+str(proof['errors']))
            results['closed_fd_and_deleted_mapping_blocks_retirement']='PASS'
        finally:mapping.close()
        # This non-leader gets private files/fs tables. Its cwd and fd cannot
        # be found through /proc/PID/fd or /proc/PID/cwd.
        ready=threading.Event();stop=threading.Event();state={}
        def private_task():
            fd=None
            try:
                libc=ctypes.CDLL(None,use_errno=True)
                check(libc.unshare(0x200|0x400)==0,'unshare thread files/fs: '+str(ctypes.get_errno()))
                fd=os.open(owner/'payload',os.O_RDONLY)
                check(libc.chdir(os.fsencode(owner))==0,'thread chdir')
                state['tid']=threading.get_native_id();state['fd']=fd
                ready.set();stop.wait(15)
            except BaseException as error:state['error']=str(error);ready.set()
            finally:
                if fd is not None:os.close(fd)
        task=threading.Thread(target=private_task);task.start()
        try:
            check(ready.wait(10) and 'error' not in state,str(state))
            proof=scan();held=[r for r in proof['references'] if r.get('tid')==state['tid']]
            check(proof['closure_proved'] and any(r['kind']=='cwd' for r in held) and
                  any(r['kind']=='fd' and r['descriptor']==state['fd'] for r in held),
                  'private task references missed: '+str(proof['errors']))
            results['nonleader_private_fd_and_cwd_blocks_retirement']='PASS'
        finally:stop.set();task.join(20);check(not task.is_alive(),'thread control timeout')
        ready_r,ready_w=os.pipe();stop_r,stop_w=os.pipe()
        child=os.fork()
        if child==0:
            os.close(ready_r);os.close(stop_w)
            try:
                libc=ctypes.CDLL(None,use_errno=True)
                check(libc.unshare(0x00020000)==0,'unshare mount namespace')
                check(libc.mount(None,b'/',None,ctypes.c_ulong(0x4000|0x40000),None)==0,'private mount propagation')
                check(libc.mount(os.fsencode(owner),os.fsencode(alias),None,ctypes.c_ulong(4096),None)==0,'bind synthetic owner')
                fd=os.open(alias/'payload',os.O_RDONLY)
                check(libc.umount2(os.fsencode(alias),2)==0,'detach synthetic bind')
                os.write(ready_w,b'R');os.read(stop_r,1);os.close(fd)
                os._exit(0)
            except BaseException:
                os.write(ready_w,b'F');os._exit(1)
        os.close(ready_w);os.close(stop_r)
        try:
            import select
            check(select.select([ready_r],[],[],10)[0],'child setup timeout')
            check(os.read(ready_r,1)==b'R','child setup failed')
            proof=scan()
            check(not proof['complete'] and not proof['closure_proved'] and
                  any(e['detail']=='reference uses detached/unobserved owner mount' for e in proof['errors']),
                  'detached owner reference not refused: '+str(proof['errors']))
            results['detached_owner_mount_refused']='PASS'
        finally:
            os.close(ready_r);os.close(stop_w)
            # Closing the pipe releases only this direct child. Reap before
            # removing fresh fixtures; the child's private namespace dies too.
            os.waitpid(child,0)
        clean=scan()
        check(clean['closure_proved'] and not clean['references'] and not clean['mounts'],str(clean['errors']))
        results['post_control_inventory']='PASS'
    print(json.dumps({'verdict':'PASS','controls':results,'host':host},sort_keys=True))


if __name__=='__main__':main()
