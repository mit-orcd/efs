#!/usr/bin/env python3
"""K236 (review C2): read() on a mount without cache rights while another mount keeps appending.

POSIX terms: mount B appends in a loop, so the file's size moves between the two GETATTRs of every round of mount A's
read(). A reads 4096 bytes at offset 0 of a 1 MiB file: the bytes did not change, read() returns 4096 in one round.
Before the fix every size change asked for another round and four of them returned -1 with EBUSY, which is no read()
errno. A size that is or was inside the range read still asks for another round, as do a truncate (content epoch) and
a new generation; a shared read out of rounds (a truncate in every round) returns EFS_ERR_NO_QUORUM (EIO, D64), never
EBUSY.

The decision (shared_read_moved) and the round loop (efs_client_read) are compiled from src/client/read.c; the round
itself is a stub that ends as shared_read_round does, with the sizes this test scripts.
With the argument `old` the decision is replaced by the rule from before the fix: the first case must then fail."""
from k559_stubs import STUB, NOW
K559 = STUB + NOW
from pathlib import Path
import subprocess, sys, tempfile
root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/read.c').read_text()
# the stub's last step is the round's own: one call, with these arguments
assert s.count('        *moved = shared_read_moved(&before, &after, offset, size);\n') == 1
a = s.index('static int shared_read_moved(')
helper = s[a:s.index('\n}\n', a) + 3]
OLD = len(sys.argv) > 1 and sys.argv[1] == 'old'
if OLD:
    b = helper.index('    return ')
    helper = helper[:b] + ('    (void)offset; (void)size;\n    return after->generation != before->generation || '
                           'after->size != before->size || after->content_epoch != before->content_epoch;\n}\n')
    helper = helper.replace('    uint64_t end = offset + size;\n', '')
w = s.index('#define READ_SNAPSHOT_ROUNDS')
loop = s[w:s.index('\n}', s.index('int efs_client_read(', w)) + 2]
a = s.index('int efs_client_read_open(')
mounted = s[a:s.index('\n}', a) + 2]
code = r'''
#include "efs/metrics.h"
#include "client_internal.h"
#include "efs/write_extent.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
struct efs_client g_client;
__thread efs_ino_t efs_client_strict_ino;
__thread uint64_t efs_client_read_began;
__thread int efs_client_read_right;
void efs_client_map_opened(efs_ino_t i){(void)i;abort();}
#define client_read_run(i,o,n,b,l,m,v) ((void)(i),(void)(o),(void)(n),(void)(b),(void)(l),(void)(m),(void)(v),abort(),EFS_ERR_IO)
static int read_open_view(efs_ino_t i,uint64_t o,size_t n,struct efs_inode *r,int *l)
{(void)i;(void)o;(void)n;(void)r;*l=0;abort();return EFS_ERR_IO;}
static uint32_t data_chunk_size(void){return 131072;}
#define READ_CHANGED 2
static __thread uint64_t t_lost_since;
#define READ_TIMED(i) struct {unsigned rounds;} timing={0};(void)timing
#define efs_wait_cancelled() 0
#define efs_client_rpc_past_deadline() 0
int efs_chunk_size_valid(uint32_t cs){return cs==131072;}
int efs_client_size_catch_up(efs_ino_t i, uint64_t at, int *grew) { (void)i; (void)at; (void)grew; abort(); }
''' + K559 + helper + r'''
/* One round: before and after are what the two GETATTRs of the round returned. */
static struct efs_inode script[16];
static unsigned rounds;
static int shared_read_round(efs_ino_t ino, uint64_t offset, size_t size, char *buf, size_t *out_len, int *moved)
{
    struct efs_inode before = script[2 * rounds], after = script[2 * rounds + 1];
    (void)ino; (void)buf;
    rounds++;
    *out_len = 0;
    *moved = shared_read_moved(&before, &after, offset, size);
    if (!*moved)
        *out_len = size;
    return EFS_OK;
}
''' + loop + mounted + r'''
static void grow(uint64_t first, uint64_t step, uint64_t epoch_step)
{
    for (unsigned i = 0; i < 16; i++) {
        memset(&script[i], 0, sizeof(script[i]));
        script[i].size = first + i * step;
        script[i].content_epoch = 1 + i * epoch_step;
        script[i].generation = 1;
    }
    rounds = 0;
}
int main(void)
{
    char buf[4096]; size_t got = 77;
    efs_client_strict_ino = 7;
    /* another mount appends 4096 bytes between every two GETATTRs: the bytes at [0, 4096) of a 1 MiB file stand */
    grow(1 << 20, 4096, 0);
    assert(efs_client_read_open(7, 0, 4096, buf, &got) == EFS_OK && got == 4096 && rounds == 1);
    /* the range reaches past the end while the file grows: that round asks again; the next one finds the end beyond it */
    grow(1 << 20, 4096, 0);
    assert(efs_client_read_open(7, (1 << 20) - 100, 4096, buf, &got) == EFS_OK && got == 4096 && rounds == 2);
    /* a truncate in every round: out of rounds, and that is EIO (D64), not EBUSY */
    grow(1 << 20, 0, 1);
    assert(efs_client_read_open(7, 0, 4096, buf, &got) == EFS_ERR_NO_QUORUM && !got && rounds == 4);
    /* a size that was past the range and is now inside it (it shrank) asks again */
    grow(1 << 20, 0, 0); script[1].size = 2048;
    assert(efs_client_read_open(7, 0, 4096, buf, &got) == EFS_OK && got == 4096 && rounds == 2);
    /* a truncate (content epoch) in the first round asks again, then the read returns */
    grow(1 << 20, 0, 0); script[1].content_epoch = 9;
    assert(efs_client_read_open(7, 0, 4096, buf, &got) == EFS_OK && got == 4096 && rounds == 2);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k236-read-growth-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-pthread', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
                    '-I' + str(root / 'src/client'), str(p), str(root / 'src/common/metrics.c'), '-o', str(p.with_suffix(''))],
                   check=True)
    run = subprocess.run([str(p.with_suffix(''))], capture_output=True, text=True)
if OLD:
    assert run.returncode and 'rounds == 1' in run.stderr, f'the old rule passed: {run.returncode} {run.stderr}'
    print('K236 shared read growth: the old rule fails the appending case, as expected')
else:
    assert run.returncode == 0, run.stderr
    print('K236 shared read growth: bytes below a moving end in one round, an end inside the range asks again, '
          'out of rounds is not EBUSY PASS')
