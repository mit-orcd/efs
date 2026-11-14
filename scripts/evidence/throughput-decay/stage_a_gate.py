"""Own-process fixed-thread start gate. No tracing or product I/O."""
import hashlib
import json
import os
from pathlib import Path
import threading
import time


def task_start(pid, tid):
    return int(Path(f'/proc/{pid}/task/{tid}/stat').read_text().rsplit(')',1)[1].split()[19])


class TaskGate:
    def __init__(self, specs, ready, go, nonce, target_file):
        self.ready,self.go,self.nonce=Path(ready),Path(go),nonce
        self.abort_flag=False
        self.release_event=threading.Event()
        self.condition=threading.Condition()
        self.tasks=[]
        self.target_file=Path(target_file).resolve()
        self.threads=[threading.Thread(target=self.run,args=(fn,i,role),name=role,daemon=True)
                      for fn,i,role in specs]
    def run(self, fn, index, role):
        tid=threading.get_native_id();pid=os.getpid()
        with self.condition:
            self.tasks.append(dict(tid=tid,starttime=task_start(pid,tid),role=role))
            self.condition.notify_all()
        if not self.release_event.wait(30):
            raise TimeoutError('Stage A gate release timed out')
        if not self.abort_flag:
            fn(index)
    def arm(self):
        for t in self.threads:t.start()
        with self.condition:
            if not self.condition.wait_for(lambda:len(self.tasks)==len(self.threads),timeout=5):
                raise TimeoutError('Stage A workers did not register')
        pid=os.getpid()
        record=dict(pid=pid,ppid=os.getppid(),uid=os.getuid(),nonce=self.nonce,
                    executable=os.readlink('/proc/self/exe'),target=str(self.target_file),
                    target_sha256=hashlib.sha256(self.target_file.read_bytes()).hexdigest(),
                    tasks=[dict(tid=pid,starttime=task_start(pid,pid),role='main'),*self.tasks])
        temp=self.ready.with_suffix('.new')
        with temp.open('x') as f:json.dump(record,f)
        os.replace(temp,self.ready)
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            if self.go.exists():
                if json.loads(self.go.read_text())!={'nonce':self.nonce}:
                    raise ValueError('Stage A go nonce mismatch')
                return record
            time.sleep(.02)
        raise TimeoutError('Stage A controller did not arm')
    def release(self):self.release_event.set()
    def abort(self):
        self.abort_flag=True;self.release_event.set()
        for t in self.threads:
            if t.ident is not None:t.join(timeout=.1)
