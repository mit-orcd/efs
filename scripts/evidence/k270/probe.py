#!/usr/bin/env python3
"""K270/K266: add byte counters and reply variants to a SCRATCH copy of the tree.

usage: probe.py SCRATCH_TREE [--stock]   (--stock: only the off-member fixture edit;
never the checkout: the edits are not for src/)

Counters live in the file named by K270_COUNTERS (u64 array, order NAMES), so
run.py reads them from outside while the mount runs. Mount knobs, probe only:
K270_NO_REFS=1 (copy path instead of fuse_reply_iov), K270_SPLICE=1
(fuse_reply_data with FUSE_BUF_SPLICE_MOVE), K270_MAXREAD=BYTES.
Every anchor must match exactly once, so a moved line fails here.
"""
import sys
from pathlib import Path

NAMES = """
rx_asm rx_asm_big rx_frames_multi rx_deliver tcp_body
hash_all hash_calls hash_frag hash_frag_calls
dec_copy dec_xor dec_healthy dec_recon
cache_put_copy cache_hit_copy cache_exact_copy cache_sub_copy cache_get_copy
copyout copyout_shared delta_copy
iov_bytes iov_calls iov_ns buf_bytes buf_calls buf_ns
req_4k req_lt128k req_lt1m req_1m req_gt1m req_chunk_unaligned
rx_direct
""".split()

HEADER = """#ifndef EFS_K270_H
#define EFS_K270_H
/* scratch-copy probe, never in src/ */
#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
enum { %s, K270_N };
__attribute__((weak)) uint64_t k270_dummy[K270_N];
__attribute__((weak)) uint64_t *k270_c = k270_dummy;
__attribute__((weak, constructor)) void k270_init(void)
{
    const char *path = getenv("K270_COUNTERS");
    if (!path || k270_c != k270_dummy) return;
    int fd = open(path, O_RDWR | O_CREAT, 0600);
    if (fd < 0 || ftruncate(fd, sizeof(k270_dummy))) abort();
    void *p = mmap(NULL, sizeof(k270_dummy), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (p == MAP_FAILED) abort();
    close(fd);
    k270_c = p;
}
#define K270(name, n) __atomic_add_fetch(&k270_c[K270_##name], (uint64_t)(n), __ATOMIC_RELAXED)
static inline uint64_t k270_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
}
#endif
""" % ", ".join("K270_" + n for n in NAMES)


def edit(tree, rel, pairs):
    path = tree / rel
    text = path.read_text()
    for old, new in pairs:
        assert text.count(old) == 1, (rel, old, text.count(old))
        text = text.replace(old, new)
    path.write_text('#include "efs/k270.h"\n' + text)


def before(line, add):
    return line, add + "\n" + line


def off_member(tree):
    """Fixture edit for BOTH trees: members share the mount's host here, which
    makes the client prefer a co-located parity fragment (XOR on a third of
    healthy chunks). A client on its own host, as on ORCD, never does."""
    path = tree / "src/client/read.c"
    text = path.read_text()
    old = "    if (g_client.local_node_id != 0) {"
    assert text.count(old) == 1
    path.write_text(text.replace(old, "    if (0) { /* k270: client treated as off-member */"))


def main(tree):
    assert not (tree / ".git").exists(), "scratch copy only"
    off_member(tree)
    (tree / "include/efs/k270.h").write_text(HEADER)
    edit(tree, "src/common/rdma_message.c", [before(
        "    memcpy(r->active+r->received,p,h.length); r->received+=h.length;",
        "    K270(rx_asm, h.length); if (h.total >= 60000) K270(rx_asm_big, h.length);\n"
        "    if (!(h.flags&EFS_RMSG_FINAL) || h.offset) K270(rx_frames_multi, 1);")])
    # K270 option 1 trees only: the one ring-to-destination copy.
    direct = "            memcpy(place,p+6+r->place_hdr,r->place_len);\n"
    path = tree / "src/common/rdma_message.c"
    text = path.read_text()
    if direct in text:
        path.write_text(text.replace(direct, direct + "            K270(rx_direct, r->place_len);\n"))
    edit(tree, "src/common/protocol.c", [
        ("            memcpy(body, pl + 1 + hdr_len, body_len);",
         "            { memcpy(body, pl + 1 + hdr_len, body_len); K270(rx_deliver, body_len); }"),
        before("    if (body_len > 0 && efs_recv_all(fd, body, body_len) != 0)",
               "    K270(tcp_body, body_len);")])
    edit(tree, "src/common/checksum.c", [before(
        "    blake3_hasher_update(&hasher, data, len);\n    blake3_hasher_finalize(&hasher, out, EFS_HASH_SIZE);\n}",
        "    K270(hash_all, len); K270(hash_calls, 1);")])
    edit(tree, "src/data/erasure.c", [before(
        "    /* A data fragment that already sits in its half of chunk (the",
        "    if (missing == 2) K270(dec_healthy, 1); else { K270(dec_recon, 1); K270(dec_xor, frag_len); }\n"
        "    if (missing != 0 && fragments[0] != chunk) K270(dec_copy, frag_len);\n"
        "    if (missing != 1 && fragments[1] != chunk + frag_len) K270(dec_copy, frag_len);")])
    edit(tree, "src/client/read.c", [
        before("    efs_hash(data, len, actual);\n    return memcmp(actual, sum",
               "    K270(hash_frag, len); K270(hash_frag_calls, 1);"),
        before("    memcpy(buf + d->off, decoded + d->off, d->len);", "    K270(delta_copy, d->len);"),
        ("        memcpy(dst, e->data, len);\n        e->tick",
         "        memcpy(dst, e->data, len); K270(cache_get_copy, len);\n        e->tick"),
        before("        memcpy(dst, e->data + off, len);", "        K270(cache_sub_copy, len);"),
        before("        memcpy(e->data, src, len);\n    }\n    e->len = len;", "        K270(cache_put_copy, len);"),
        before("                memcpy(dst, c->data, len);", "                K270(cache_exact_copy, len);"),
        before("            memcpy(dst, e->data, len);\n            *published", "            K270(cache_hit_copy, len);"),
        before("            memcpy(buf + total, jobs[i].chunk + chunk_off, to_copy);", "            K270(copyout, to_copy);"),
        before("                memcpy(buf + (from - offset), jobs[j].chunk + (from - start), to - from);",
               "                K270(copyout_shared, to - from);")])
    edit(tree, "src/client/efs_fuse/ll_run.c", [
        before("    /* Zero-copy reply: a chunk-aligned read",
               "    if (size <= 4096) K270(req_4k, 1); else if (size < 131072) K270(req_lt128k, 1);\n"
               "    else if (size < 1048576) K270(req_lt1m, 1); else if (size == 1048576) K270(req_1m, 1);\n"
               "    else K270(req_gt1m, 1);\n"
               "    if ((off | (off_t)size) & 131071) K270(req_chunk_unaligned, 1);"),
        ("    if (efs_client_strict_ino != ino && virt_kind(ino) == 0",
         '    if (!getenv("K270_NO_REFS") && efs_client_strict_ino != ino && virt_kind(ino) == 0'),
        ("            fuse_reply_iov(req, iov, nr);\n",
         "            uint64_t t0 = k270_ns(), sent = 0;\n"
         "            for (int i = 0; i < nr; i++) sent += refs[i].len;\n"
         '            if (getenv("K270_SPLICE")) {\n'
         "                struct { struct fuse_bufvec v; struct fuse_buf more[LL_READ_REFS_MAX]; } b;\n"
         "                memset(&b, 0, sizeof(b));\n"
         "                b.v.count = (size_t)nr;\n"
         "                struct fuse_buf *parts = b.v.buf;\n"
         "                for (int i = 0; i < nr; i++) { parts[i].size = refs[i].len; parts[i].mem = iov[i].iov_base; }\n"
         "                fuse_reply_data(req, &b.v, FUSE_BUF_SPLICE_MOVE);\n"
         "            } else\n"
         "                fuse_reply_iov(req, iov, nr);\n"
         "            K270(iov_ns, k270_ns() - t0); K270(iov_bytes, sent); K270(iov_calls, 1);\n"),
        ("        fuse_reply_buf(req, buf, (size_t)n);\n    if (owned)",
         "    {\n        uint64_t t0 = k270_ns();\n        fuse_reply_buf(req, buf, (size_t)n);\n"
         "        K270(buf_ns, k270_ns() - t0); K270(buf_bytes, n); K270(buf_calls, 1);\n    }\n    if (owned)")])
    edit(tree, "src/client/efs_fuse/main.c", [
        ('            "-omax_read=1048576,max_threads=128,max_idle_threads=8")!=0)goto failed;',
         '            getenv("K270_MAXREAD") ? "-omax_read=4194304,max_threads=128,max_idle_threads=8"\n'
         '            : "-omax_read=1048576,max_threads=128,max_idle_threads=8")!=0)goto failed;')])
    edit(tree, "src/client/efs_fuse/plock_init.c", [
        ("        conn->max_read = 1u << 20;\n",
         '        conn->max_read = getenv("K270_MAXREAD") ? 4u << 20 : 1u << 20;\n'
         '        if (getenv("K270_SPLICE")) {\n'
         "            fuse_set_feature_flag(conn, FUSE_CAP_SPLICE_WRITE);\n"
         "            fuse_set_feature_flag(conn, FUSE_CAP_SPLICE_MOVE);\n"
         "        }\n"),
        ("            conn->max_write = want;\n",
         "            conn->max_write = want;\n"
         '        if (getenv("K270_MAXREAD")) conn->max_write = 4u << 20; /* libfuse sizes max_pages from it */\n'
         '        fprintf(stderr, "k270: max_write=%u\\n", conn->max_write);\n')])
    print("probed", tree)


if __name__ == "__main__":
    if "--stock" in sys.argv:
        assert not (Path(sys.argv[1]) / ".git").exists(), "scratch copy only"
        off_member(Path(sys.argv[1]).resolve())
    else:
        main(Path(sys.argv[1]).resolve())
