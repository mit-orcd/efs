#!/usr/bin/env python3
"""K171: how long an O_APPEND write() waits for the inode's publication slot.

usage: stage_busy_probe.py   (from the source root; needs only a C compiler)

The reserve loop of efs_fuse/append.c, as tests/test_append_stage_order.py builds
it, with efs_client_append_stage_enter refusing BUSY every time, 30 s of budget
and a stopped clock that usleep advances. Prints what the loop returns, after how
many attempts and how much sleep.
At 176d6b2c7: 400 attempts, 800 ms, 29200 ms of budget left. Since the stage
queues for the slot, a BUSY from it is the end of that wait and ends the write at
the first attempt, with nothing slept in the loop
(tests/test_append_stage_order.py holds that; the wait itself is
tests/test_append_prepared.py's).
"""
import ast, os, shlex, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
sys.dont_write_bytecode = True


def prefix(path, last):
    """The names a test binds, up to and including its assignment to `last`."""
    nodes = []
    for node in ast.parse(path.read_text()).body:
        nodes.append(node)
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', None) == last for t in node.targets):
            break
    names = {'__file__': str(path)}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), names)
    return names


# The harness of the stage-order test, with its stage stubs in place of the budget test's.
source = (root / 'tests/test_append_stage_order.py').read_text()
head = source[:source.index("c+=r\'\'\'\nstatic void finish")]
names = {'__file__': str(root / 'tests/test_append_stage_order.py')}
exec(compile(head, 'test_append_stage_order.py', 'exec'), names)
code = names['c'] + r'''
int main(void){
 struct efs_append_stage stage={0};off_t off;
 reset();free_stripe_unused();deadline=now+30000;stage_busy=100000;
 uint64_t from=now;
 int rc=append_reserve_offset(1,8,&off,&stage);
 printf("rc=%s attempts=%d reserve_rpcs=%u waited_ms=%llu budget_left_ms=%llu\n",
        rc==-EAGAIN?"-EAGAIN":"other",stage_calls,calls,
        (unsigned long long)(now-from),(unsigned long long)(deadline-now));
 return rc!=-EAGAIN;
}
'''
code = code.replace('free_stripe_unused();', '(void)free_stripe;')
with tempfile.TemporaryDirectory(prefix='efs-k171-stage-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                   ['-std=gnu11', '-include', str(root / 'tests/k171_wait_stubs.h'), '-Wall', '-pthread',
                    str(p), '-o', str(p.with_suffix(''))],
                   check=True, timeout=60)
    sys.exit(subprocess.run([str(p.with_suffix(''))], timeout=10).returncode)
