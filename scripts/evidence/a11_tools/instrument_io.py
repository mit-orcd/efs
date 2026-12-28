#!/usr/bin/env python3
"""Add observational callbacks to a private source build."""
from pathlib import Path


def replace(text, token, value):
    if text.count(token) != 1:
        raise ValueError(f"expected a unique trace site: {token}")
    return text.replace(token, value)


CLOCK = """#include <time.h>

static uint64_t a11_tools_now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000u + (uint64_t)ts.tv_nsec;
}

"""


def timed_call(code, call, field, value):
    trace = f'    fprintf(stderr, "A11_TOOLS_{field} size=%zu ns=%llu\\n",\n'
    trace += f'            (size_t)({value}), (unsigned long long)(a11_tools_now_ns() - a11_start));'
    stamp = "    uint64_t a11_start = a11_tools_now_ns();"
    return replace(code, call, "\n".join((stamp, call, trace)))


fuse = Path("src/client/efs_fuse/main.c")
code = replace(fuse.read_text(), '#include <poll.h>\n', '#include <poll.h>\n' + CLOCK)
for call, field, value in (
    ("    ll_write_run(req, ino, buf, size, off, fi);", "WRITE", "size"),
    ("    ll_write_buf_run(req, ino, bufv, off, fi);", "WRITE_BUF", "a11_size"),
    ("    ll_fsync_run(req, ino, datasync, fi);", "FSYNC", "0"),
    ("    ll_flush_run(req, ino, fi);", "FLUSH", "0"),
):
    code = timed_call(code, call, field, value)
code = replace(code, "    uint64_t a11_start = a11_tools_now_ns();\n    ll_write_buf_run",
               "    size_t a11_size = fuse_buf_size(bufv);\n"
               "    uint64_t a11_start = a11_tools_now_ns();\n    ll_write_buf_run")
fuse.write_text(code)

read = Path("src/client/efs_fuse/ll_run.c")
code = read.read_text()
start = code.index("void ll_read(fuse_req_t req")
close = code.index("\n}\n", start)
prefix = code[:start] + CLOCK
body = code[start:close]
body = replace(body, "\n{\n", "\n{\n    uint64_t a11_start = a11_tools_now_ns();\n")
body += ('\n    fprintf(stderr, "A11_TOOLS_READ size=%zu ns=%llu\\n",\n'
         '            size, (unsigned long long)(a11_tools_now_ns() - a11_start));')
read.write_text(prefix + body + code[close:])

rpc = Path("src/client/inode_rpc.c")
token = """    int rc = rpc_send_recv_dual(EFS_MSG_REPORT_CHUNKS, buf, wire_len,
                                EFS_MSG_REPORT_CHUNKS_REPLY, &r, sizeof(r),
                                recv_ms);"""
clock_site = "#include "
rpc_text = rpc.read_text()
idx = rpc_text.index(clock_site)
rpc_text = rpc_text[:idx] + "#include <stdint.h>\n" + CLOCK + rpc_text[idx:]
rpc.write_text(replace(rpc_text, token,
                       "    uint64_t a11_report_start = count ? a11_tools_now_ns() : 0;\n" + token +
                       '\n    if (count) fprintf(stderr, "A11_TOOLS_REPORT records=%u bytes=%u ns=%llu\\n",\n'
                       '                       (unsigned)count, (unsigned)wire_len,\n'
                       '                       (unsigned long long)(a11_tools_now_ns() - a11_report_start));'))
