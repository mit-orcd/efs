"""k109-dbg-patch.py TREE...: tests/live/k109_dbg.py = the K109 driver plus a stack dump of node 1 if its stop is
still running 42 s after the SIGTERM."""
import sys
from pathlib import Path
for tree in sys.argv[1:]:
    t = (Path(tree) / 'tests/live/k109_stalled_member_unmount.py').read_text()
    a = '                c.procs[1].terminate()\n                c.wait_log(1,'
    assert t.count(a) == 1
    t = t.replace(a, '''                c.procs[1].terminate()
                def dump(p=c.procs[1]):
                    if p.poll() is None:
                        print('STACKS node 1, 42 s after SIGTERM\\n' + subprocess.run(['eu-stack', '-p', str(p.pid)], capture_output=True, text=True).stdout, flush=True)
                        print('NODE1 LOG\\n' + '\\n'.join(l[:300] for l in c.log(1).splitlines()[-60:]), flush=True)
                import threading
                tm = threading.Timer(42, dump); tm.daemon = True; tm.start()
                c.wait_log(1,''')
    (Path(tree) / 'tests/live/k109_dbg.py').write_text(t)
