#!/usr/bin/env python3
"""K171: each mutant of the writeback and PUT pools' and the put-ticket owner's
use of progress.h must fail the test named with it.

Each runs on a copy of src/, include/, deps/ and tests/, in its own process group under
a time limit. A mutant is killed by an assertion, a contract abort or a hang; a
build error counts as survived.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import shutil
import signal
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
LIMIT_S = 60
WB, PUT = 'src/client/efs_fuse/writeback.c', 'src/client/write.c'
WORKER, QUEUE, SHARD = 'test_wb_worker_budget', 'test_write_queue', 'test_put_pool_budget'
OWNER, TICKET, RPC = 'src/client/put_ticket_owner.c', 'test_k171_ticket_wait', 'test_put_ticket_rpc'

MUTANTS = {
    'writeback: a popped job is not followed': (
        WB, 'efs_line_busy(&g_wb.room, (unsigned)wid, job.rec);', '', WORKER),
    'writeback: the worker does not join its job': (
        WB, 'efs_wait_scope_join(&joined, job.rec, 0);', 'efs_wait_scope_join(&joined, NULL, 0);', WORKER),
    'writeback: a pop wakes nobody': (
        WB, 'job.rec);\n        efs_line_wake(&g_wb.room);', 'job.rec);', WORKER),
    'writeback: a job carries no record': (
        WB, 'g_wb.q[g_wb.tail].rec = efs_wait_record();', 'g_wb.q[g_wb.tail].rec = NULL;', QUEUE),
    'writeback: a queued job renews nobody': (
        WB, 'efs_line_served(&g_wb.room);', '', QUEUE),
    'writeback: a stop wakes nobody': (
        WB, 'efs_line_wake(&g_wb.room); /* each', '/* each', QUEUE),
    'PUT: a popped job is not followed': (
        PUT, 'efs_line_busy(&g_put_sh[si].room, 0, job->rec);', '', SHARD),
    'PUT: the worker does not join its job': (
        PUT, 'efs_wait_scope_join(&joined, job->rec, 0);', 'efs_wait_scope_join(&joined, NULL, 0);', SHARD),
    'PUT: a pop wakes nobody': (
        PUT, 'job->rec);\n        efs_line_wake(&g_put_sh[si].room);', 'job->rec);', SHARD),
    'PUT: a job carries no record': (
        PUT, 'jobs[i].rec = efs_wait_record();', 'jobs[i].rec = NULL;', SHARD),
    'a refused step of the caller\'s own job holds it': (
        'src/client/progress.c', 'if (v.end && !source->of_self)', 'if (v.end)', SHARD),
    'PUT: a queued job renews nobody': (
        PUT, 'efs_line_served(&g_put_sh[si].room);', '', SHARD),
    'ledger: a settle wakes nobody': (
        OWNER, 'if (freed) efs_line_wake(&g_ledger.room);', '(void)freed;', TICKET),
    'ledger: a never-sent release wakes nobody': (
        OWNER, 'efs_line_wake(&g_ledger.room);\n    } else if (e) {', '} else if (e) {', TICKET),
    'ledger: a finished PUT asks for no settle': (
        OWNER, 'if (kick) efs_client_put_settle_kick();\n}\n\nvoid efs_client_put_done', '(void)kick;\n}\n\nvoid efs_client_put_done', TICKET),
    'ledger: a taken slot renews nobody': (
        OWNER, 'efs_line_served(&g_ledger.room);', '', TICKET),
    'ledger: a newcomer takes a slot past the head': (
        OWNER, 'if (g_ledger.n >= LEDGER_MAX || g_ledger.room.head) {', 'if (g_ledger.n >= LEDGER_MAX) {', TICKET),
    'ledger: the second cuts a thread deadline': (
        OWNER, 'efs_wait_current() || efs_client_rpc_deadline_ms()', 'efs_wait_current()', TICKET),
    'stream: waits right after listing': (
        OWNER, 'enlisted = 1;\n            efs_client_put_settle_kick();',
        'enlisted = 1;\n            efs_client_put_settle_kick();\n            if (stream_wait(&full, &wait, wait_end) != EFS_OK) break;', TICKET),
    'stream: any stream renews': (
        OWNER, 'if (s->shard == ticket_shard(&t[j]) && t[j].id.seq < s->seq)', 'if (t[j].id.seq < s->seq)', TICKET),
    'stream: a newer ticket renews': (
        OWNER, ' && t[j].id.seq < s->seq)', ')', TICKET),
    'stream: a retirement wakes nobody': (
        OWNER, 'if (renewed) efs_cv_broadcast(&g_ledger.retired);', '(void)renewed;', TICKET),
    'stream: a retirement does not renew': (
        OWNER, 'efs_wait_moved(w, me->retired_ms);', '', TICKET),
    'stream: every refusal pauses': (
        OWNER, 'if (!efs_client_put_stream_full(out)) {', 'if (1) {', TICKET),
    'RPC: a full stream is asked again here': (
        'src/client/inode_rpc.c', 'if(reply.rc==EFS_ERR_BUSY && !probe_only && efs_client_put_stream_full(ticket))',
        'if(0 && efs_client_put_stream_full(ticket))', RPC),
}


def run(test, path=None, text=None):
    """(exit status or None for a hang, stderr)"""
    with tempfile.TemporaryDirectory(prefix='efs-k171-pool-mut-') as d:
        for tree in ('src', 'include', 'deps', 'tests'):
            shutil.copytree(root / tree, Path(d) / tree,
                            ignore=shutil.ignore_patterns('*.o', '__pycache__'))
        if path:
            (Path(d) / path).write_text(text)
        child = subprocess.Popen(
            [sys.executable, f'tests/{test}.py'], cwd=d, env={**os.environ, 'TMPDIR': d},
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors='replace',
            start_new_session=True)
        try:
            _, err = child.communicate(timeout=LIMIT_S)
            return child.returncode, err
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            _, err = child.communicate()
            return None, err


def judge(item):
    name, (path, old, new, test) = item
    source = (root / path).read_text()
    assert source.count(old) == 1, f'{name}: pattern found {source.count(old)} times'
    rc, err = run(test, path, source.replace(old, new))
    # A build error would prove nothing.
    killed = rc is None or (rc != 0 and 'error:' not in err and any(
        s in err for s in ('ssert', 'progress-contract', 'TimeoutExpired')))
    why = 'time limit' if rc is None else 'hang' if 'TimeoutExpired' in err else 'assertion'
    return killed, name, f'{test}: {why}', err


for test in (WORKER, QUEUE, SHARD, TICKET, RPC):
    rc, err = run(test)
    assert rc == 0, f'the unmutated {test} must pass:\n{err}'
with ThreadPoolExecutor(4) as pool:
    results = list(pool.map(judge, MUTANTS.items()))
for killed, name, where, err in results:
    print(f'{"KILLED " if killed else "SURVIVED"} {name}: {where}')
    if not killed:
        print(err[-1500:])
survivors = sum(not r[0] for r in results)
print(f'{len(results) - survivors} of {len(results)} killed')
sys.exit(1 if survivors else 0)
