#!/usr/bin/env python3
"""python3 live_over.py <built tree> <tcp|rdma> <test file under tests/> [args]: run a live K106/K114 test of the tree
over the named transport. The test pins `env['EFS_TRANSPORT'] = 'tcp'`; this runs its source with that one line set to
the transport, listeners taken from K205B_PORTS=<first>-<last>, and its work directory kept so that the member and mount
logs can be checked: every efsd and efs-fuse transport line is printed and, over rdma, each mount must have logged
"RDMA transport up". Then the work directory is removed (EFS_K205B_RM, default rm -rf) when the test passed."""
import glob, os, re, shlex, socket, subprocess, sys, tempfile
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
transport, name, args = sys.argv[2], sys.argv[3], sys.argv[4:]
assert transport in ('tcp', 'rdma'), transport
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402

first, last = (int(x) for x in os.environ['K205B_PORTS'].split('-'))
pool = iter(range(first, last + 1))


def free_port(host=k33_daemons.HOST, udp=False):
    for port in pool:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
            except OSError:
                continue
        return port
    raise AssertionError('K205B_PORTS exhausted')


k33_daemons.free_port = free_port
path = tree / 'tests' / name
source = path.read_text()
pin = "env['EFS_TRANSPORT'] = 'tcp'"
assert source.count(pin) == 1, name
work = tempfile.mkdtemp(prefix='efs-k205b-live-', dir=os.environ.get('TMPDIR'))
os.environ.update(TMPDIR=work, K106_KEEP='1', K114_KEEP='1')
tempfile.tempdir = None
sys.argv = [str(path)] + args
rc = 1
try:
    exec(compile(source.replace(pin, f"env['EFS_TRANSPORT'] = {transport!r}"), str(path), 'exec'),
         {'__name__': '__main__', '__file__': str(path)})
    rc = 0
except SystemExit as e:
    rc = e.code or 0
finally:
    logs = glob.glob(work + '/**/*.log', recursive=True)
    said, cuts, silent, mounts_up = set(), [], [], []
    for log in logs:
        text = Path(log).read_text(errors='replace')
        said |= set(re.findall(r'(?:efsd|efs-fuse): transport [^\n]*', text))
        cuts += re.findall(r'node-waiter-cut: [^\n]*', text)
        silent += re.findall(r'node-dial-silent: [^\n]*', text)
        if 'efs-fuse: transport' in text:
            mounts_up.append('RDMA transport up' in text)
    for line in sorted(said):
        print(line)
    print(f'live_over {name} {" ".join(args)} transport={transport} rc={rc} node-waiter-cut={len(cuts)} '
          f'node-dial-silent={len(silent)} mounts={len(mounts_up)} mounts-with-rdma={sum(mounts_up)}')
    for line in cuts[:4] + silent[:4]:
        print('  ' + line)
    if transport == 'rdma' and rc == 0 and not (mounts_up and all(mounts_up)):
        rc = 1
        print('live_over FAIL: a mount did not use RDMA')
    if rc == 0:
        subprocess.run(shlex.split(os.environ.get('EFS_K205B_RM', 'rm -rf')) + [work], stdout=subprocess.DEVNULL)
    else:
        print(f'live_over kept {work}')
sys.exit(rc)
