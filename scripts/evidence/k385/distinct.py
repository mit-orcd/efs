"""K385 distinct-host TCP, private cluster, one mount at a time. Retain evidence."""
import json, re, sys, time, subprocess
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'task-gd'))
import gd_lib as gd

p = Path(sys.argv[1])
cl = json.loads(p.read_text())
gd.use(cl)
c, g = gd.control(cl)
g.step = print
node = c.nodes[2]
m = cl['mounts'][0]
io = """
import sys, time, os
path = sys.argv[1]
data = bytes([int(sys.argv[2])]) * (4194304+5)
def call(fn,*args):
    t = time.monotonic_ns()
    try:
        result = fn(*args)
    except OSError as exc:
        print(fn.__name__, -1, 'errno', exc.errno)
        raise
    finally:
        print(fn.__name__, 'ns', time.monotonic_ns()-t)
    print(fn.__name__, len(result) if isinstance(result, bytes) else result or 0)
    return result
assert os.path.ismount(os.path.dirname(path))
fd = call(os.open,path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
try:
    assert call(os.write,fd,data)==len(data)
    call(os.fsync,fd)
finally:
    call(os.close,fd)
fd = call(os.open,path,os.O_RDONLY)
try:
    assert call(os.read,fd,len(data)+1)==data
    assert call(os.read,fd,1)==b''
finally:
    call(os.close,fd)
print('exact')
"""

def check(pair):
    rc, msg = pair
    if rc:
        raise RuntimeError((rc, msg[-500:]))

def write(name, value):
    rc, text, err = gd.ssh(m['host'], f"python3 -u - {m['path']}/{name} {value}", io)
    print(name, text, err)
    check((rc, text + err))
    assert 'exact' in text

def health(label, wait=False):
    deadline = time.monotonic()+240
    while True:
        rc, text = gd.mgmt(cl, cl['source'], 'status', cl['seed'])
        if rc == 1 and label.startswith('O') and 'node 3: down' in text and '1 unreachable' in text:
            print(label, 'status rc 1 with member 3 down')
        else:
            check((rc, text))
        match = re.search(r'^Degraded chunks: (\d+).*$', text, re.M)
        assert match, text
        print(label, match[0])
        if not wait or int(match[1]) == 0:
            return int(match[1])
        assert time.monotonic() < deadline

def unmount(label):
    check(c.client_stop(g,m))
    log = gd.client_log(m)
    (p.parent/(label+'.log')).open('x').write(log)
    totals = [s for s in log.splitlines() if 'degraded acknowledgements at unmount:' in s]
    print(label, totals)
    assert len(totals)==1
    return sum(map(int,re.findall(r'=(\d+)', totals[0])))

if sys.argv[2:] == ['--resume-after-O0']:
    m['path'] += '-control'
    assert gd.client_log(m).count('degraded acknowledgement, fragment') == 33
    assert health('rebuilt0') == 0
    start = 1
else:
    for role in cl['nodes']+cl['mounts']:
     h=role['host']
     cmd='test ! -e '+cl['screen_root']+' && command -v screen && test -x '+c.q.source(h)+'/efs-mgmt'
     if 'store' in role:
      cmd+=' && test -w /data1/11 && test ! -e '+cl['private_cluster']['root']+' && test -z "$(ss -ltnH sport = :'+role['addr'].split(':')[1]+')"'
     else: cmd+=' && test -r /dev/fuse && test ! -e '+cl['private_cluster']['mount_root']
     if cl['transport']=='rdma':cmd+=' && grep -q ACTIVE /sys/class/infiniband/mlx5_2/ports/1/state'
     subprocess.run([cl['ssh'],h,cmd],check=True)
     print('preflight',h)

    check(c.owned_setup(g))
    write('warm', 222)
    assert health('warm') == 0
    for i in range(100):
        check(c.stop_node(g,node))
        check(c.start_node(g,node))
        write(f'R{i}',i+1)
        assert health(f'R{i}') == 0
    assert unmount('restart') == 0
    m['path'] += '-control'
    check(c.client_start(g,m))
    start = 0
for i in range(start, 10):
    check(c.stop_node(g,node))
    try:
        write(f'O{i}',i+101)
        count = health(f'O{i}')
    finally:
        check(c.start_node(g,node))
    assert count > 0
    assert health(f'rebuilt{i}', True) == 0
assert unmount('control') > 0
check(c.stop_cluster(g))
print('normal teardown complete')

