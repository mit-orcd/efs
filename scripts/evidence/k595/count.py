#!/usr/bin/env python3
"""K595: a test build of src/client/write.c that counts the waits for POLLOUT before a fragment is sent.

usage: count.py TREE   (patches TREE/src/client/write.c in place; never commit the result)
The mount prints a "K595" line for every send whose socket was not writable at once (with the bytes queued in it and
its granted send buffer) and the totals at exit: polls asked, not writable at once, given up, longest wait."""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/client/write.c'
s = p.read_text()

NOTE = r'''
#include <sys/ioctl.h>
#include <linux/sockios.h>
static uint64_t k595_sends, k595_notready, k595_missed, k595_max_ms;
/* per member (node id 1..3): how long after the send loop began its fragment was written */
static uint64_t k595_n[4], k595_sum_us[4], k595_top_us[4], k595_late[4];
static uint64_t k595_us(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000u + (uint64_t)t.tv_nsec / 1000u;
}
static void k595_sent(uint32_t node, uint64_t us)
{
    if (node > 3)
        return;
    __atomic_fetch_add(&k595_n[node], 1, __ATOMIC_RELAXED);
    __atomic_fetch_add(&k595_sum_us[node], us, __ATOMIC_RELAXED);
    __atomic_fetch_add(&k595_late[node], us > 20000, __ATOMIC_RELAXED);
    if (us > __atomic_load_n(&k595_top_us[node], __ATOMIC_RELAXED))
        __atomic_store_n(&k595_top_us[node], us, __ATOMIC_RELAXED);
}
static void k595_total(void)
{
    for (int n = 1; n <= 3; n++)
        fprintf(stderr, "K595 member %d: sends=%llu after_loop_start_avg_us=%llu max_us=%llu over_20ms=%llu\\n", n,
                (unsigned long long)k595_n[n], (unsigned long long)(k595_n[n] ? k595_sum_us[n] / k595_n[n] : 0),
                (unsigned long long)k595_top_us[n], (unsigned long long)k595_late[n]);
    fprintf(stderr, "K595 total sends=%llu notready=%llu missed=%llu max_ms=%llu\n", (unsigned long long)k595_sends,
            (unsigned long long)k595_notready, (unsigned long long)k595_missed, (unsigned long long)k595_max_ms);
}
static void k595_note(int fd, uint32_t len, int ready, uint64_t ms, int missed)
{
    if (__atomic_fetch_add(&k595_sends, 1, __ATOMIC_RELAXED) == 0)
        atexit(k595_total);
    if (ready)
        return;
    __atomic_fetch_add(&k595_notready, 1, __ATOMIC_RELAXED);
    __atomic_fetch_add(&k595_missed, missed, __ATOMIC_RELAXED);
    if (ms > __atomic_load_n(&k595_max_ms, __ATOMIC_RELAXED))
        __atomic_store_n(&k595_max_ms, ms, __ATOMIC_RELAXED);
    int queued = -1, buf = -1;
    socklen_t bl = sizeof(buf);
    (void)ioctl(fd, SIOCOUTQ, &queued);
    (void)getsockopt(fd, SOL_SOCKET, SO_SNDBUF, &buf, &bl);
    fprintf(stderr, "K595 wait ms=%llu missed=%d queued=%d sndbuf=%d frag=%u\n", (unsigned long long)ms, missed, queued,
            buf, len);
}
'''


def sub(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)


sub('static int put_fragments_parallel_once(', NOTE + '\nstatic int put_fragments_parallel_once(')
if 'int64_t send_until = 0;' not in s:  # the loop before K595: one poll per member
    sub('            int pr = poll(&p, 1, wait_ms);\n',
        '            struct pollfd z = p;\n'
        '            int k595_ready = poll(&z, 1, 0) > 0 && (z.revents & POLLOUT);\n'
        '            uint64_t k595_t0 = report_clock_ms();\n'
        '            int pr = poll(&p, 1, wait_ms);\n'
        '            k595_note(p.fd, frag_len, k595_ready, report_clock_ms() - k595_t0, pr == 0);\n')
else:  # one poll for all: the sockets as the first pass finds them, and the members given up (max_ms is not measured)
    sub('    int64_t send_until = 0;\n', '    int64_t send_until = 0;\n    int k595_first = 1;\n')
    sub('        int pr = !tcp ? 0 :',
        '        if (k595_first) {\n'
        '            struct pollfd z[EFS_NUM_FRAGMENTS];\n'
        '            memcpy(z, pfds, sizeof(z));\n'
        '            (void)poll(z, EFS_NUM_FRAGMENTS, 0);\n'
        '            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)\n'
        '                if (z[i].fd >= 0)\n'
        '                    k595_note(z[i].fd, frag_len, (z[i].revents & POLLOUT) != 0, 0, 0);\n'
        '            k595_first = 0;\n'
        '        }\n'
        '        int pr = !tcp ? 0 :')
    sub('/* No request sent on this connection: safely return it to pool. */\n',
        '/* No request sent on this connection: safely return it to pool. */\n'
        '                __atomic_fetch_add(&k595_missed, 1, __ATOMIC_RELAXED);\n')
# both loops: the time from the loop's start to each send
sub('    /* Send on every live conn before waiting', '    uint64_t k595_loop = k595_us();\n    /* Send on every live conn before waiting')
head, tail = s.split('uint64_t k595_loop = k595_us();', 1)
assert tail.count('pending[i] = 1;\n') >= 1
s = head + 'uint64_t k595_loop = k595_us();' + tail.replace('pending[i] = 1;\n', 'pending[i] = 1;\n            k595_sent(nodes[i], k595_us() - k595_loop);\n', 1)
p.write_text(s)
