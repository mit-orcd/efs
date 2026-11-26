#!/usr/bin/env python3
"""Reclaim replay fixture controls; not a replacement for the full reclaim gate.

Portable fixture model: python3 scripts/evidence/k170-reclaim-torn.py --model
Actual Linux fixture: make -j4 tests/test_reclaim
  python3 scripts/evidence/k170-reclaim-torn.py --binary tests/test_reclaim
Add --case segment for the temporary segment-fence replay controls.
Use a native TMPDIR with the product's required free space. The actual binary
must be built from the reviewed source, with its normal/sanitizer build recorded.
The original Linux TSan failure remains a failure; these runs cannot replace it.
"""
import argparse
import errno
import os
from pathlib import Path
import re
import resource
import shlex
import signal
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]

def no_core():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

def run(argv, scratch):
    proc = subprocess.Popen(argv, env=dict(os.environ, TMPDIR=str(scratch)),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True, preexec_fn=no_core)
    try:
        out, err = proc.communicate(timeout=30)
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)
    finally:
        # The fixture forks: close this invocation's entire group on timeout
        # before TemporaryDirectory removes its owned payload.
        try: os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError: pass
        proc.wait(timeout=5)
        proc.stdout.close(); proc.stderr.close()

def absent_receipt(result):
    return re.search(r'torn-tail inspection: stat_rc=-1 errno=%d .*records=0 segments=0 retired=1\b' % errno.ENOENT,
                     result.stderr) is not None

def actual(binary, scratch, case):
    binary = str(Path(binary).resolve(strict=True))
    mode = 'torn-tail' if case == 'torn' else 'segment-replay'
    label = 'torn tail cut: ok' if case == 'torn' else 'segment record replays: ok'
    good = run([binary, '--' + mode], scratch)
    assert good.returncode == 0 and label in good.stdout, good.stdout + good.stderr
    bad = run([binary, '--' + mode + '-retired-control'], scratch)
    receipt = absent_receipt(bad) if case == 'torn' else segment_retired_receipt(bad)
    assert bad.returncode != 0 and receipt, bad.stdout + bad.stderr
    print('Actual reclaim %s: held inspection PASS; retired control fails the original assertion as expected' % case)

MODEL = r'''
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>
struct { int reclaim_fail_closed; } S;
struct { int hold; pthread_mutex_t mu; pthread_cond_t work; } rj =
    {0, PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER};
struct efs_reclaim_status { unsigned long long journal_records, journal_segments, retired; } status;
static char segment[8192];
static int skip_cut, inode_present=1, torn_retirement_control;
#define EFS_ERR_STALE -1
static void last_seg(char *out, size_t n, void *seq) { (void)seq; snprintf(out,n,"%s",segment); }
static void wait_drained(void) {
    assert(!rj.hold);
    if (!status.retired) { assert(!unlink(segment)); status.retired=1; }
    status.journal_records=status.journal_segments=0; inode_present=0;
}
/* MODEL ONLY: real recovery truncation/retirement are exercised by --binary.
 * Schedule retirement immediately when unheld, before the caller can stat. */
static void boot(void) {
    status.journal_records=status.journal_segments=1;
    if (!skip_cut) assert(!truncate(segment,RJ_HDR_BYTES+RJ_REC_BYTES));
    if (!rj.hold) wait_drained();
}
static void server_reclaim_status(void *server, struct efs_reclaim_status *out) { (void)server; *out=status; }
static int put(int ino,int ci,int root) { (void)ino; (void)ci; (void)root; return EFS_ERR_STALE; }
static int inode_dir_exists(int ino) { (void)ino; return inode_present; }
'''

def model(scratch):
    source = (ROOT / 'tests/test_reclaim.c').read_text()
    start = source.index('static void t_torn(void)')
    fixture = source[start:source.index('\n}\n', start) + 3]
    product = (ROOT / 'src/server/reclaim.c').read_text()
    constants = '\n'.join(re.findall(r'^#define RJ_(?:HDR|REC)_BYTES .*$', product, re.M))
    assert len(constants.splitlines()) == 2
    main = r'''
int main(int argc, char **argv) {
    assert(argc==3); snprintf(segment,sizeof(segment),"%s",argv[1]); skip_cut=atoi(argv[2]);
    int fd=open(segment,O_CREAT|O_EXCL|O_WRONLY,0600); assert(fd>=0);
    assert(!ftruncate(fd,RJ_HDR_BYTES+RJ_REC_BYTES)); assert(!close(fd));
    t_torn(); assert(status.retired==1); return 0;
}
'''
    for name, body, skip in [('held', fixture, '0'),
                             ('unheld', fixture.replace('rj.hold=!torn_retirement_control;', 'rj.hold=torn_retirement_control;'), '0'),
                             ('uncut', fixture, '1')]:
        src = scratch / (name + '.c'); binary = scratch / name
        src.write_text(constants + '\n' + MODEL + body + main)
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                       ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', str(src), '-o', str(binary)],
                       check=True, capture_output=True, text=True, timeout=30)
        result = run([str(binary), str(scratch / (name + '.seg')), skip], scratch)
        if name == 'held':
            assert result.returncode == 0, result.stderr
        elif name == 'unheld':
            assert result.returncode != 0 and absent_receipt(result), result.stderr
        else:
            assert result.returncode != 0 and 'torn-tail inspection: stat_rc=0' in result.stderr, result.stderr
        print('Fixture model %s: PASS%s' % (name, '' if name == 'held' else ' (expected assertion detected)'))

def segment_retired_receipt(result):
    return 'segment replay inspection: put_rc=0 records=0 segments=0 retired=1' in result.stderr

SEGMENT_MODEL = r'''
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
struct { int reclaim_fail_closed; } S;
struct { int hold; pthread_mutex_t mu; pthread_cond_t work; } rj =
    {0, PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER};
struct efs_reclaim_status { unsigned long long journal_records, journal_segments, retired; } status;
static int segment_retirement_control, seg_phase, fenced, file_present, omit_fence;
static char seg_body[1];
#define EFS_PACK_ACTIVE 1
#define EFS_ERR_STALE -1
static void seg_setup(int id) { (void)id; file_present=1; }
static void wait_drained(void) {
    assert(!rj.hold); fenced=0; file_present=0;
    status.journal_records=status.journal_segments=0; status.retired=1;
}
/* MODEL ONLY: retain/remove a temporary fence; --binary runs real recovery. */
static void boot(void) {
    fenced=!omit_fence; status.journal_records=status.journal_segments=1;
    if (!rj.hold) wait_drained();
}
static int server_segment_put(void *server, const void *body, unsigned long bytes) {
    (void)server; (void)body; (void)bytes;
    if (!seg_phase || fenced) return EFS_ERR_STALE;
    file_present=1; return 0;
}
static int seg_file(int id) { (void)id; return file_present; }
static void server_reclaim_status(void *server, struct efs_reclaim_status *out) { (void)server; *out=status; }
'''

def segment_model(scratch):
    source = (ROOT / 'tests/test_reclaim.c').read_text()
    start = source.index('static void t_segment_replay(void)')
    fixture = source[start:source.index('\n}\n', start) + 3]
    for name in ('held', 'retired', 'missing-fence'):
        main = '\nint main(void) { segment_retirement_control=%d; omit_fence=%d; t_segment_replay(); return 0; }\n' % (name == 'retired', name == 'missing-fence')
        src = scratch / (name + '.c'); binary = scratch / name
        src.write_text(SEGMENT_MODEL + fixture + main)
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                       ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', str(src), '-o', str(binary)],
                       check=True, capture_output=True, text=True, timeout=30)
        result = run([str(binary)], scratch)
        if name == 'held': assert result.returncode == 0, result.stderr
        elif name == 'retired': assert result.returncode != 0 and segment_retired_receipt(result), result.stderr
        else: assert result.returncode != 0 and 'put_rc=0 records=1 segments=1 retired=0' in result.stderr, result.stderr
        print('Segment fixture model %s: PASS%s' % (name, '' if name == 'held' else ' (expected assertion detected)'))

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--model', action='store_true')
    choice.add_argument('--binary')
    parser.add_argument('--case', choices=('torn', 'segment'), default='torn')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='efs-torn-control-') as directory:
        scratch = Path(directory)
        if args.model: (model if args.case == 'torn' else segment_model)(scratch)
        else: actual(args.binary, scratch, args.case)
