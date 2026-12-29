#!/usr/bin/env python3
"""K517: only Linux errno values may cross the FUSE reply boundary."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from k510_site import reply_c

source = Path(__file__).resolve().parents[1] / 'src/client/efs_fuse/ll_run.c'
code = r"""
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
typedef void *fuse_req_t;
static int replied, count;
static void fuse_reply_err(fuse_req_t req, int err)
{
    (void)req;
    replied = err;
    count++;
}
""" + reply_c(source.read_text()) + r"""
int main(void)
{
    int bad = 0;
    for (int e = 1; e <= 4200; ++e) {
        count = 0;
        replied = -1;
        ll_reply_err(NULL, e, "ll_lookup", 0);
        if (e == EFS_ERRNO_FIND_LIMIT || e == EBUSY)
            printf("input=%d reply=%d\n", e, replied);
        if (count != 1 || replied < 1 || replied >= 4096 ||
            (e == EFS_ERRNO_FIND_LIMIT && replied != EBUSY) ||
            (e == EBUSY && replied != EIO) ||
            (e < 4096 && e != EBUSY && replied != e)) {
            if (!bad) printf("first failure: input=%d reply=%d count=%d\n", e, replied, count);
            bad++;
        }
    }
    printf("K517: 1..4200, %d wrong\n", bad);
    return bad != 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 'reply.c'
    exe = src.with_suffix('')
    src.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) +
                   ['-std=gnu11', '-Wall', '-Werror', str(src), '-o', str(exe)], check=True)
    result = subprocess.run([str(exe)], capture_output=True, text=True)
    print(result.stdout, end='')
    raise SystemExit(result.returncode)
