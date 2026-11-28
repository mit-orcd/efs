"""Reuse only positively identical tables whose possible sharers are all frozen.

The caller supplies independently pinned, frozen task start identities. Live
host tasks never get reuse. Any syscall error falls back to the full scan.
"""
import ctypes,os,platform
from readiness import check

def compare_files(left,right):
    number={'aarch64':272,'x86_64':312}.get(platform.machine())
    if number is None:raise OSError('unsupported kcmp architecture')
    libc=ctypes.CDLL(None,use_errno=True)
    result=libc.syscall(number,left,right,2,0,0) # KCMP_FILES, not KCMP_FILE.
    if result<0:
        error=ctypes.get_errno();raise OSError(error,os.strerror(error))
    return result

class FrozenTables:
    def __init__(self,tasks,frozen,compare=compare_files):
        self.compare=compare;self.reuse={};self.outside=set(tasks)-set(frozen)
        # Only reuse within a thread group; all external possible sharers must
        # compare unequal to its frozen leader before any table is reused.
        leaders={pid for pid in tasks.values() if pid in frozen}
        for leader in leaders:
            try:
                if any(compare(leader,other)==0 for other in self.outside):continue
                shared=[tid for tid,pid in tasks.items() if pid==leader and tid!=leader and tid in frozen and compare(leader,tid)==0]
            except OSError:continue
            self.reuse.update({tid:leader for tid in shared})
    def verify(self):
        for leader in set(self.reuse.values()):
            check(all(self.compare(leader,other)!=0 for other in self.outside),'live task shares reused frozen table')
        for tid,leader in self.reuse.items():
            check(self.compare(leader,tid)==0,'frozen descriptor table relation changed')
