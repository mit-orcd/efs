#!/usr/bin/env python3
"""K279. Exercise the product's private wait and the distinct external FD contract.

Use real ring operations, framing, credits and socket retirement. Schedule the
producer synchronously at the arm fence or on entry to poll, without sleeps.
Only verbs operations are stubbed. Linux uses eventfd, other hosts use a pipe.
"""
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
source = Path(os.environ.get("EFS_RDMA_SOURCE", root / "src/common/rdma.c")).read_text()


def function(prefix):
    start = re.search("^" + re.escape(prefix) + r"[^;{]*\{", source, re.M).start()
    return source[start:source.index("\n}", start) + 2] + "\n"


ring = re.search(r"^#define EFS_RDMA_PEND_RING\s+\d+", source, re.M).group()
owner = re.search(r"^#define OWNER_ADD\(.*\\\n.*", source, re.M).group()
fields = source[source.index("    int efd;"):source.index("    int cur_buf;")]
code = r'''
#define _GNU_SOURCE
#include "efs/common.h"
#include "efs/rdma_message.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/eventfd.h>
#endif
#define EFS_RDMA_RECV_ALIGN 0
''' + ring + "\n" + owner + r'''
struct efs_rdma_conn {
''' + fields + r'''
    int broken, tcp_fd, cur_buf, nrecv;
    uint32_t cur_len, max_frame;
    int64_t assembly_end_us;
    uint64_t ctrl_rx, rx_frames, rx_bytes, assembly_peak, app_rx, logical_rx,
             reposted_data, advertised_data, tcp_app_rx;
    struct efs_rmsg_credits credits;
    struct efs_rmsg_rx messages;
    uint8_t recv_bufs[2][128];
};
static struct efs_rdma_conn c;
static struct efs_rmsg_budget budget = {4096, 0};
static int peer, signal_fd, producer, owner_writes, producer_writes, waits, reposts;
enum schedule { NONE, AT_FENCE, AT_POLL };
static enum schedule when;
static int64_t now_us(void) { return 1000; }
static int reap_or_dead(struct efs_rdma_conn *rc) { (void)rc; return 0; }
static int efs_rdma_recv_repost(struct efs_rdma_conn *rc) { (void)rc; reposts++; return 0; }
static int send_credit(struct efs_rdma_conn *rc) { (void)rc; return 0; }
static ssize_t counted_write(int fd, const void *p, size_t n) {
    assert(fd == c.efd && n == sizeof(uint64_t));
    if (producer) producer_writes++; else owner_writes++;
    return write(signal_fd, p, n);
}
#define write counted_write
''' + function("static void pend_push(") + r'''
static void publish(unsigned kind) {
    int slot = kind == EFS_RMSG_CREDIT;
    struct efs_rmsg_header h = {.kind = kind, .id = 1};
    if (!slot) {
        h.total = h.length = 5;
        h.flags = EFS_RMSG_FINAL;
        memcpy(c.recv_bufs[slot] + EFS_RMSG_ENVELOPE, "\0\0\0\1\052", 5);
    }
    assert(!efs_rmsg_encode(c.recv_bufs[slot], &h));
    producer = 1;
    pend_push(&c, slot, EFS_RMSG_ENVELOPE + h.length);
    producer = 0;
}
static void arm_fence(int order) {
    assert(order == __ATOMIC_SEQ_CST && c.efd_armed);
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
    if (when == AT_FENCE) { when = NONE; publish(EFS_RMSG_DATA); }
}
static int counted_poll(struct pollfd *pf, nfds_t n, int ms) {
    if (ms) {
        assert(c.efd_armed && ms == 1);
        waits++;
        if (when == AT_POLL) { when = NONE; publish(EFS_RMSG_DATA); }
    }
    return poll(pf, n, ms);
}
#define __atomic_thread_fence arm_fence
#define poll counted_poll
''' + "".join(function(p) for p in (
    "static void efd_arm(", "static inline void efd_disarm(", "static int pend_pop(",
    "static void pend_drain_efd(", "static int message_progress(", "static int tcp_retired(",
    "static int message_pause(", "int efs_rdma_message_ready(", "int efs_rdma_message_wait(",
    "int efs_rdma_reply_fd(")) + r'''
#undef poll
#undef write
#undef __atomic_thread_fence
static void start(void) {
    memset(&c, 0, sizeof(c));
    waits = owner_writes = producer_writes = reposts = 0;
    when = NONE;
    int tcp[2];
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, tcp));
    c.tcp_fd = tcp[0]; peer = tcp[1];
#ifdef __linux__
    c.efd = signal_fd = eventfd(0, EFD_NONBLOCK);
    assert(c.efd >= 0);
#else
    int fd[2];
    assert(!pipe(fd) && !fcntl(fd[0], F_SETFL, O_NONBLOCK));
    c.efd = fd[0]; signal_fd = fd[1];
#endif
    c.nrecv = 1; /* one frame per progress call, so a credit can precede a pause */
    c.max_frame = sizeof(c.recv_bufs[0]);
    assert(!efs_rmsg_rx_init(&c.messages, &budget, 4096, c.max_frame, 4096, 2));
    assert(!efs_rmsg_credit_init(&c.credits, 4, 4));
}
static void finish(void) {
    assert(!c.efd_armed && when == NONE);
    efs_rmsg_rx_destroy(&c.messages);
    assert(!budget.used);
    close(c.tcp_fd);
    if (peer >= 0) close(peer);
    if (signal_fd != c.efd) close(signal_fd);
    close(c.efd);
}
static int readable(int fd) {
    struct pollfd p = {fd, POLLIN, 0};
    return poll(&p, 1, 0) == 1 && (p.revents & POLLIN);
}
static void delivered(void) {
    const struct efs_rmsg_view *v = efs_rmsg_rx_peek(&c.messages);
    assert(v && v->len == 5 && v->frame[4] == 42 && c.app_rx == 1 && !c.broken);
    efs_rmsg_rx_release(&c.messages);
    assert(!efs_rdma_message_ready(&c) && !readable(c.efd));
    assert(c.pr_head == c.pr_tail);
}
int main(void) {
    setbuf(stdout, NULL);
    for (int i = NONE; i <= AT_POLL; i++) {
        start();
        when = (enum schedule)i;
        if (when == NONE) publish(EFS_RMSG_DATA);
        assert(!message_pause(&c, 2000) && !c.efd_armed);
        assert(efs_rdma_message_ready(&c) == 1 && reposts == 1);
        delivered();
        printf("%s delivered=1 owner_writes=%d producer_writes=%d blocking_polls=%d\n",
               i == NONE ? "queued" : i == AT_FENCE ? "during-arm" : "after-recheck",
               owner_writes, producer_writes, waits);
        assert(owner_writes == 0);
        assert(producer_writes == (i != NONE) && waits == (i == AT_POLL));
        finish();
    }
    start();
    assert(efs_rmsg_credit_take(&c.credits) == 1);
    publish(EFS_RMSG_CREDIT);
    publish(EFS_RMSG_DATA);
    assert(efs_rdma_message_wait(&c, 1) == EFS_OK);
    assert(c.ctrl_rx == 1 && c.credits.returned == 1 && reposts == 2);
    assert(!owner_writes && !producer_writes && !waits);
    delivered();
    finish();

    start();
    publish(EFS_RMSG_DATA);
    assert(readable(efs_rdma_reply_fd(&c)) && owner_writes == 1);
    assert(efs_rdma_message_ready(&c) == 1);
    delivered();
    finish();

    start();
    producer = 1;
    pend_push(&c, -1, 0);
    producer = 0;
    assert(producer_writes == 1 && readable(c.efd));
    finish();
    for (int queued = 0; queued <= 1; queued++) {
        start();
        if (queued) publish(EFS_RMSG_DATA);
        close(peer); peer = -1;
        assert(message_pause(&c, 2000) < 0 && c.broken);
        finish();
    }
    start();
    publish(EFS_RMSG_DATA);
    assert(message_pause(&c, now_us()) < 0 && c.broken && !owner_writes && !waits);
    finish();
    puts("K279 credit/data, external FD, error wake, TCP loss, deadline PASS");
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix="efs-k279-") as tmp:
    src = Path(tmp) / "pause.c"
    exe = Path(tmp) / "pause"
    src.write_text(code)
    cc = shlex.split(os.getenv("CC", "cc"))
    flags = cflags()
    if "-fsanitize=thread" in flags and "clang" not in cc[0]:
        flags.append("-Wno-error=tsan")
    subprocess.run(cc + ["-std=gnu11", "-O2", "-g", "-pthread", "-Wall", "-Wextra", "-Werror",
                         "-I" + str(root / "include")] + flags +
                   [str(src), str(root / "src/common/rdma_message.c"), "-o", str(exe)], check=True)
    raise SystemExit(subprocess.run(wrap() + [str(exe)], timeout=timeout(10)).returncode)
