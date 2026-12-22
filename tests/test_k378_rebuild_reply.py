"""Compile the rebuild sender's initial reply handling against wire fixtures."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


class RebuildReply(unittest.TestCase):
    def test_quota_reply(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "src/server/raft_host.c").read_text()
        sender = source.split("static int dg_put_fragment(", 1)[1]
        decode = sender.split("    uint64_t epoch = 0;", 1)[1].split("    free(reply);", 1)[0]
        caller = sender.split("rc = dg_put_fragment(h, ex,", 1)[1]
        caller = caller.split("\n", 1)[1].split("    rc = dg_propose_clear(", 1)[0]
        code = f"""
#include <assert.h>
#include <stdio.h>
#include "efs/put_upload.h"
static int decode(uint8_t type, void *reply, uint32_t rlen) {{
    int rc;
    uint64_t epoch = 0;
    {decode}
    (void)epoch;
    return rc;
}}
static int skip, retry, g_dg_node_defer[3], g_dg_pass = 7;
static int dg_skip(int node, int t0) {{ (void)node; (void)t0; return ++skip; }}
static void dg_retry_set(int gi, int node, int key) {{
    (void)gi; (void)node; (void)key; retry++;
}}
#define efs_telemetry_log(...) ((void)0)
static int caller_action(int rc) {{
    struct {{ unsigned rebuild_failures; }} state = {{0}};
    struct {{ __typeof__(&state) s; }} host = {{&state}}, *h = &host;
    struct {{ int nodes[1]; }} item = {{{{2}}}}, *d = &item;
    int fi = 0, gi = 0, t0 = 0, key = 0, skip_ms;
    {caller}
    return 1;
}}
static void check_action(int rc) {{
    skip = retry = g_dg_node_defer[2] = 0;
    assert(caller_action(rc) == 0);
    assert(skip == 1 && retry == 1 && g_dg_node_defer[2] == g_dg_pass);
}}
int main(void) {{
    uint8_t reply[EFS_PUT_REPLY_LEN];
    const int errors[] = {{EFS_ERR_QUOTA, EFS_ERR_BUSY, EFS_ERR_STALE, EFS_ERR_IO}};
    for (unsigned i = 0; i < sizeof(errors) / sizeof(errors[0]); i++) {{
        efs_put_reply_encode(errors[i], 0xff, 1, 0, NULL, reply);
        int actual = decode(EFS_MSG_REBUILD_PUT_REPLY, reply, sizeof(reply));
        printf("%d %d\\n", actual, errors[i]);
        check_action(actual);
    }}
    reply[0] = 255;
    check_action(decode(EFS_MSG_REBUILD_PUT_REPLY, reply, sizeof(reply)));
    assert(decode(EFS_MSG_REBUILD_PUT_REPLY, reply, sizeof(reply)) == EFS_ERR_IO);
    assert(decode(EFS_MSG_REBUILD_PUT_REPLY, reply, sizeof(reply)-1) == EFS_ERR_IO);
    assert(decode(EFS_MSG_PUT_CHUNK_REPLY, reply, sizeof(reply)) == EFS_ERR_IO);
    return 0;
}}
"""
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "rebuild-reply"
            subprocess.run(
                [*shlex.split(os.environ.get("CC", "cc")), "-std=c99",
                 "-I", str(root / "include"), "-x", "c", "-", "-o", str(binary)],
                input=code, text=True, check=True,
            )
            output = subprocess.check_output([str(binary)], text=True)
        for line in output.splitlines():
            actual, expected = line.split()
            self.assertEqual(actual, expected, "rebuild wire reply must survive decoding")


if __name__ == "__main__":
    unittest.main()
