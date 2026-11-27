#!/usr/bin/env python3
"""Root-only inventory qualification in a disposable, admitted Linux VM.

Creates only fresh /tmp fixtures. A direct child makes a private mount namespace,
opens a bind-mounted synthetic file, lazily detaches that private bind for the
negative control, then exits. No EFS workload, service or preserved store access.
"""
import ctypes,json,os,signal,tempfile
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
