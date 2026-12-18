#!/usr/bin/env python3
"""K372 (b) sliced harness: host_abandon_map from src/server/raft_host.c, compiled alone.

The function is sliced out by name, so the real mapping runs. Its one callee, set_inode_rc
(raft_host.c, 'static void set_inode_rc'), is a stub here: it is only asked for error status, and the
real one sets a non-OK status for every rc other than EFS_OK (the asserts check status != OK only).
Cases: STALE sealed=1; OK, EXIST, OVERFLOW known=1 sealed=0; BUSY and NOT_PRIMARY known=0, status not OK.
"""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src", "server", "raft_host.c")

STUB = r"""
static void set_inode_rc(struct efs_msg_inode_reply *out, int rc, int hint)
{
    (void)hint;
    out->status = rc == EFS_ERR_NOT_PRIMARY ? EFS_INODE_RPC_NOT_PRIMARY : EFS_INODE_RPC_ERROR;
}
"""

MAIN = r"""
#include <stdio.h>
#include <string.h>
static int fails;
#define CHECK(c, m) do { if (!(c)) { fprintf(stderr, "FAIL %s: %s\n", __func__, m); fails++; } } while (0)
static void run(int rc, int want_known, int want_sealed, int want_ok)
{
    struct efs_msg_retained_abandon_reply out;
    memset(&out, 0, sizeof(out));
    out.rpc.status = EFS_INODE_RPC_INVAL;
    host_abandon_map(rc, -1, &out);
    if (want_ok) CHECK(out.rpc.status == EFS_INODE_RPC_OK, "status OK");
    else CHECK(out.rpc.status != EFS_INODE_RPC_OK, "error status, not OK");
    CHECK(out.known == want_known, "known");
    CHECK(out.sealed == want_sealed, "sealed");
}
int main(void)
{
    run(EFS_ERR_STALE, 1, 1, 1);      /* seal applied now */
    run(EFS_OK, 1, 0, 1);             /* created: the receipt answers */
    run(EFS_ERR_EXIST, 1, 0, 1);      /* a recorded EEXIST verdict */
    run(EFS_ERR_OVERFLOW, 1, 0, 1);   /* K199: a recorded refusal */
    run(EFS_ERR_BUSY, 0, 0, 0);       /* a pending transaction: not a verdict, never sealed */
    run(EFS_ERR_NOT_PRIMARY, 0, 0, 0);
    if (fails) { fprintf(stderr, "%d failure(s)\n", fails); return 1; }
    printf("test_k372_abandon_map: OK\n");
    return 0;
}
"""


def slice_function(text, header):
    start = text.index(header)
    depth = 0
    seen = False
    for i in range(start, len(text)):
        c = text[i]
        if c == "{":
            depth += 1
            seen = True
        elif c == "}":
            depth -= 1
            if seen and depth == 0:
                return text[start:i + 1]
    raise SystemExit("slice: unbalanced braces for " + header)


def main():
    with open(SRC, encoding="utf-8") as f:
        text = f.read()
    fn = slice_function(text, "static void host_abandon_map(")
    if "set_inode_rc" not in fn:
        raise SystemExit("slice: host_abandon_map no longer calls set_inode_rc; update the stub")
    src = '#include "efs/protocol.h"\n#include <string.h>\n' + STUB + fn + "\n" + MAIN
    with tempfile.TemporaryDirectory() as d:
        c = os.path.join(d, "abandon_map.c")
        exe = os.path.join(d, "abandon_map")
        with open(c, "w") as f:
            f.write(src)
        subprocess.run(["cc", "-std=c99", "-Wall", "-Werror", "-I", os.path.join(ROOT, "include"),
                        "-I", os.path.join(ROOT, "src", "common"), "-o", exe, c], check=True)
        return subprocess.run([exe]).returncode


if __name__ == "__main__":
    sys.exit(main())
