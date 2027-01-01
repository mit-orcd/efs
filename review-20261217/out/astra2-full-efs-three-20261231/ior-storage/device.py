"""Sample the store's block device and the specific member, outside its data path."""
import os, time, threading, csv
from pathlib import Path
class Device:
    def __init__(self, slot, member, folder):
        dev=slot.stat().st_dev
        self.path=Path('/sys/dev/block/%d:%d'%(os.major(dev),os.minor(dev))).resolve(strict=True)
        self.proc=Path('/proc/%d/stat'%member.pid)
        self.slot=slot
        self.member=member
        self.out=folder/'store-device.tsv'
        self.stop=threading.Event()
        self.error=None
        self.rows=[]
        self.thread=threading.Thread(target=self.collect,daemon=True)
        self.thread.start()
    def collect(self):
        try:
            while not self.stop.is_set():
                t=time.monotonic_ns()
                x=list(map(int,(self.path/'stat').read_text().split()))
                p=self.proc.read_text().rsplit(')',1)[1].split()
                self.rows.append([t,time.time_ns(),self.slot,self.path.name,x[0],x[4],x[5],x[6],x[7],x[8],x[9],x[10],*(x[15:17] if len(x)>=17 else ['','']),int(p[11]),int(p[12]),int(p[17]),os.sysconf('SC_CLK_TCK')])
                self.stop.wait(max(.01, .1-(time.monotonic_ns()-t)/1e9))
        except Exception as e:
            self.error=repr(e)
    def finish(self):
        self.stop.set()
        self.thread.join(4)
        if self.error:print('device sample failed:',self.error,flush=True)
        with self.out.open('x') as f:
            w=csv.writer(f,delimiter='\t')
            w.writerow('ns epoch_ns slot device reads writes merged sectors write_ms in_flight busy_ms time_in_queue_ms flushes flush_ms utime stime threads ticks_per_s'.split())
            w.writerows(self.rows)
