#!/usr/bin/env python3
import os, sys, json, socket, subprocess, time, signal, select, struct, re, ctypes, traceback
from pathlib import Path

mode, source, directory, address = sys.argv[1:5]
S = Path(source); D = Path(directory)
sys.path.insert(0, str(S / 'tests'))
CONTROL = 25699
FRAG = re.compile(r'^\d+\.\d+\.\d+$')

def log(*a):
    print(*a, flush=True)

def terminate(sig, frame):
    raise SystemExit('signal %d' % sig)
signal.signal(signal.SIGTERM, terminate)

class Channel:
    def __init__(self, sock):
        self.s = sock; self.buf = b''
    def send(self, obj):
        self.s.sendall((json.dumps(obj) + '\n').encode())
    def pop(self):
        if b'\n' not in self.buf:
            return None
        line, self.buf = self.buf.split(b'\n', 1)
        return json.loads(line)
    def recv(self, timeout=300):
        end = time.monotonic() + timeout
        while True:
            o = self.pop()
            if o is not None:
                if o.get('type') == 'error':
                    raise RuntimeError(o.get('error'))
                return o
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError('control response timed out')
            r, _, _ = select.select([self.s], [], [], left)
            if r:
                b = self.s.recv(65536)
                if not b:
                    raise EOFError('control connection closed')
                self.buf += b

def fragments(roots):
    out = set()
    for members in roots.values():
        for root in members:
            for dp, dn, fs in os.walk(Path(root) / 'data' / 'exports'):
                for f in fs:
                    if FRAG.match(f):
                        out.add(os.path.join(dp, f))
    return out

libc = ctypes.CDLL(None, use_errno=True)

def server():
    import k33_daemons as k
    k.EFSD = S / 'efsd'
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((address, CONTROL)); listener.listen(1); listener.settimeout(900)
    log('waiting for mount host')
    sock, peer = listener.accept()
    listener.close()
    ch = Channel(sock)
    results = []
    try:
      for n in (1, 4, 14):
        env = {a:b for a,b in os.environ.items() if not a.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = 'tcp'
        c = k.Cluster(D / 'tmp', 'd%d' % n, (1,2,3), env, hosts={i:address for i in (1,2,3)})
        roots = {i:[c.dir / ('n%d' % i) / ('r%d' % r) for r in range(n)] for i in (1,2,3)}
        procs = {}
        try:
          for i in (1,2,3):
            for r in roots[i]: r.mkdir(parents=True)
            spec = ','.join(map(str, roots[i]))
            Path(spec).mkdir(parents=True, exist_ok=True)
            procs[i] = c.start(i, join=None if i == 1 else 1, store=spec, quota='4G')
          c.wait_members((1,2,3),3,timeout=120)
          ch.send({'type':'cluster','dirs':n,'endpoint':c.ep(1)})
          assert ch.recv()['type'] == 'mounted'
          for case in ('many','single'):
            before = fragments(roots)
            ch.send({'type':'write','case':case})
            assert ch.recv()['type'] == 'written'
            target = fragments(roots) - before
            if not target:
                raise RuntimeError('NOTRUN: no fragments written')
            fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            if fd < 0: raise OSError(ctypes.get_errno(), 'inotify_init1')
            try:
              watches = {}
              for dp in sorted(set(os.path.dirname(p) for p in target)):
                  wd = libc.inotify_add_watch(fd, os.fsencode(dp), 0x00000200)
                  if wd < 0: raise OSError(ctypes.get_errno(), 'inotify_add_watch '+dp)
                  watches[wd] = dp
              removed = set(); events = []
              def drain(now):
                while True:
                  try: data = os.read(fd, 262144)
                  except BlockingIOError: break
                  off = 0
                  while off < len(data):
                    wd, mask, cookie, size = struct.unpack_from('iIII',data,off); off += 16
                    name = os.fsdecode(data[off:off+size].split(b'\0',1)[0]); off += size
                    if mask & 0x4000: raise RuntimeError('inotify overflow')
                    if wd in watches and mask & 0x200:
                      p = os.path.join(watches[wd],name)
                      if p in target and p not in removed:
                        removed.add(p); events.append(now)
              ch.send({'type':'ready','fragments':len(target)})
              begin = ch.recv()
              assert begin['type'] == 'begin'
              t0 = time.monotonic()
              unlink_s = None
              while True:
                now = time.monotonic()
                drain(now)
                msg = ch.pop()
                if msg is not None:
                  if msg.get('type') == 'unlinked':
                    unlink_s = msg['seconds']
                  else:
                    raise RuntimeError('unexpected client message '+str(msg))
                if len(removed) == len(target) and unlink_s is not None:
                  break
                if now-t0 > 180:
                  left = sorted(target-removed)
                  raise RuntimeError('NOTRUN: removal incomplete %d/%d remaining examples %r' % (len(removed),len(target),left[:5]))
                c.check_alive()
                ready,_,_ = select.select([fd,sock],[],[],0.005)
                if sock in ready:
                  b = sock.recv(65536)
                  if not b: raise EOFError('client disconnected during removal')
                  ch.buf += b
              first = events[0]-t0; last=events[-1]-t0
              active=max(last-first,0.000001)
              res={'dirs':n,'case':case,'fragments':len(target),'unlink_s':round(unlink_s,3),
                   'first_s':round(first,3),'last_s':round(last,3),
                   'active_fragments_s':round((len(target)-1)/active,1),
                   'total_fragments_s':round(len(target)/last,1)}
              results.append(res); log('K356 '+json.dumps(res))
              ch.send({'type':'result','result':res})
            finally:
              os.close(fd)
          ch.send({'type':'next'})
          assert ch.recv()['type'] == 'unmounted'
        finally:
          c.stop_all()
          for i,p in procs.items():
            lines=[l for l in c.log(i).splitlines() if 'shutdown: outcome=' in l]
            log('STOP dirs=%d node=%d rc=%s %s' % (n,i,p.returncode,lines[-1] if lines else 'no shutdown line'))
      ch.send({'type':'end'})
      (D/'results.json').write_text(json.dumps(results,indent=2))
    except BaseException as e:
      try: ch.send({'type':'error','error':repr(e)})
      except Exception: pass
      raise
    finally:
      sock.close()

def fstype(path):
    return subprocess.run(['findmnt','-rn','-M',str(path),'-o','FSTYPE'],capture_output=True,text=True).stdout.strip()

def client():
    end=time.monotonic()+900
    while True:
      try:
        s=socket.create_connection((address,CONTROL),timeout=5)
        break
      except OSError:
        if time.monotonic()>end: raise
        time.sleep(1)
    s.settimeout(None)
    ch=Channel(s)
    mount=Path(os.environ['EFS_MOUNT_ROOT'])
    mount.mkdir(parents=True,exist_ok=True)
    p=None
    def unmount():
      nonlocal p
      if p is None: return
      if fstype(mount):
        r=subprocess.run(['fusermount3','-u',str(mount)],capture_output=True,text=True)
        if r.returncode: raise RuntimeError('unmount failed: '+r.stderr)
      try: p.wait(timeout=30)
      except subprocess.TimeoutExpired:
        p.terminate(); p.wait(timeout=30)
      if fstype(mount): raise RuntimeError('mount remains')
      log('UNMOUNTED',mount,'efs-fuse rc',p.returncode)
      p=None
    try:
      while True:
        msg=ch.recv(timeout=900)
        if msg['type']=='end': break
        assert msg['type']=='cluster'
        n=msg['dirs']
        m=mount/('d%d'%n); m.mkdir()
        mount=m
        with open(D/'tmp'/('mount-%d.log'%n),'w') as lf:
          p=subprocess.Popen([str(S/'efs-fuse'),msg['endpoint'],str(m),'-f','-ofsname=none,subtype=efs-fuse'],
                             stdout=lf,stderr=subprocess.STDOUT,env=dict(os.environ,EFS_TRANSPORT='tcp'))
        end=time.monotonic()+30
        while not fstype(m):
          if p.poll() is not None or time.monotonic()>end:
            raise RuntimeError('mount did not come up')
          time.sleep(.1)
        try:
          if fstype(mount) not in ('fuse.efs','fuse.efs-fuse'):
            raise RuntimeError('unexpected mount type '+fstype(mount))
          log('MOUNTED',mount,fstype(mount))
          ch.send({'type':'mounted'})
          while True:
            w=ch.recv()
            if w['type']=='next': break
            assert w['type']=='write'
            if fstype(mount) not in ('fuse.efs','fuse.efs-fuse'):
              raise RuntimeError('mount lost')
            case=w['case']
            names=[mount/('%s-%03d'%(case,i)) for i in range(64 if case=='many' else 1)]
            blocks=2 if case=='many' else 128
            block=os.urandom(1024*1024)
            for name in names:
              with open(name,'wb',buffering=0) as f:
                for _ in range(blocks):
                  data=memoryview(block)
                  while data:
                    written=f.write(data); data=data[written:]
                os.fsync(f.fileno())
            ch.send({'type':'written'})
            r=ch.recv(); assert r['type']=='ready'
            if fstype(mount) not in ('fuse.efs','fuse.efs-fuse'):
              raise RuntimeError('mount lost')
            ch.send({'type':'begin'})
            t=time.monotonic()
            for name in names: os.unlink(name)
            elapsed=time.monotonic()-t
            missing=0
            for name in names:
              try: os.stat(name)
              except FileNotFoundError: missing+=1
            if missing != len(names): raise RuntimeError('unlinked file still visible')
            ch.send({'type':'unlinked','seconds':elapsed})
            r=ch.recv(); assert r['type']=='result'
            log('K356 '+json.dumps(r['result']))
        finally:
          unmount()
          mount=mount.parent
        ch.send({'type':'unmounted'})
    except BaseException as e:
      try: unmount()
      except Exception as u: log('cleanup:',u)
      try: ch.send({'type':'error','error':repr(e)})
      except Exception: pass
      raise
    finally:
      unmount()
      s.close()

if __name__=='__main__':
    (server if mode=='server' else client)()
