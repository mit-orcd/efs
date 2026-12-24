#!/usr/bin/env python3
"""K484: the mount's retry around the session start (efs_fuse/main.c), compiled from the source with stubs.

Only "no answer" (EFS_ERR_NET) is asked again, after the hold step. A wrong protocol, a wrong cluster and a refused
identity end at the first try; a member that stays full is named; a start that never answers ends inside the bound.
"""
import subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
src = (ROOT / 'src/client/efs_fuse/main.c').read_text()
a = src.index('    int session_rc;\n')
loop = src[a:src.index('    if (session_rc != EFS_OK) {', a)]

C = r"""
#include <stdio.h>
#include <string.h>
#include "efs/common.h"
#include "efs/busy_pace.h"
#define EFS_BOOT_MARGIN_MS 1000
static long long now, g_boot_deadline_ms = 35000, try_ms = 4000, hold_ms;
static int script[2], fenced, calls, holds, unheld;
static long long boot_now_ms(void) { return now; }
static int efs_client_session_start(void) { now += try_ms; return calls > 999 ? EFS_OK : script[calls++ ? 1 : 0]; }
__attribute__((unused)) static int usleep_(unsigned us) { now += us / 1000; return 0; }
#define usleep usleep_
typedef unsigned useconds_t;
static int efs_client_session_fenced(void) { return fenced; }
static int boot_hold_members(void) { holds++; now += hold_ms; return unheld ? -1 : 0; }
static int run(void)
{
    int ret = 0, out_rc = 0;
@LOOP@
    out_rc = session_rc;
out:
    return ret ? 1000 : out_rc;
}
static int bad;
static void is(const char *name, int first, int then, int f, int u, long long hms, int rc, int c, int h)
{
    script[0] = first; script[1] = then; fenced = f; unheld = u; hold_ms = hms; now = 0; calls = holds = 0;
    int got = run();
    int ok = got == rc && (c < 0 || calls == c) && (h < 0 || holds == h) && now < g_boot_deadline_ms;
    printf("%s %s: rc=%d tries=%d holds=%d end=%lld ms\n", ok ? "ok  " : "FAIL", name, got, calls, holds, now);
    bad += !ok;
}
int main(void)
{
    is("answered", EFS_OK, EFS_OK, 0, 0, 0, EFS_OK, 1, 0);
    is("wrong protocol", EFS_ERR_PROTO, EFS_OK, 0, 0, 0, EFS_ERR_PROTO, 1, 0);
    is("wrong cluster", EFS_ERR_NET, EFS_OK, 1, 0, 0, EFS_ERR_NET, 1, 0);
    is("refused identity", EFS_ERR_FENCED, EFS_OK, 1, 0, 0, EFS_ERR_FENCED, 1, 0);
    is("no answer, then one", EFS_ERR_NET, EFS_OK, 0, 0, 0, EFS_OK, 2, 1);
    is("member stays full", EFS_ERR_NET, EFS_OK, 0, 1, 30000, 1000, 1, 1);
    is("held, never answers", EFS_ERR_NET, EFS_ERR_NET, 0, 0, 0, EFS_ERR_NET, -1, -1);
    is("the hold took the time", EFS_ERR_NET, EFS_OK, 0, 0, 29000, EFS_ERR_NET, 1, 1);
    try_ms = 0;   /* NET at once: paced, not a spin */
    is("answers NET at once", EFS_ERR_NET, EFS_ERR_NET, 0, 0, 0, EFS_ERR_NET, -1, -1);
    if (calls > 60) { printf("FAIL asked %d times\n", calls); bad++; }
    return bad != 0;
}
"""

with tempfile.TemporaryDirectory() as d:
    c = Path(d) / 't.c'
    c.write_text(C.replace('@LOOP@', loop))
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-I', str(ROOT / 'include'), '-o', d + '/t', str(c)], check=True)
    sys.exit(subprocess.run([d + '/t']).returncode)
