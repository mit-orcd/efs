#!/usr/bin/env python3
"""python3 shutdown_probe.py <tree>: in a COPY of the tree, shut the socket of any forwarded raft mutation that has
waited 3 s, and log how the receive ends. Evidence runs only; never commit the patched source.

Shows whether shutdown() of a member-to-member connection's fd ends its receive (over RDMA the fd is the control
socket) before anything is built on that:
  raft-host: probe-cut to= rdma= fd= waited_ms=
  raft-host: probe-done to= rdma= rc= ms= after_cut_ms= drop_ms=     (only exchanges that were cut)
to= is the raft id (member number - 1). rc is the exchange's result, after_cut_ms the time from shutdown() to the
receive's return, drop_ms the time server_peer_conn_drop() took afterwards.
"""
import sys
from pathlib import Path

path = Path(sys.argv[1]) / 'src/server/raft_host.c'
text = path.read_text()


def replace_once(old, new):
    global text
    assert text.count(old) == 1, old
    text = text.replace(old, new)


replace_once('''static int host_rpc_submit(struct efs_raft_host *h, int rid, uint8_t group,''', '''#include <sys/socket.h>
#define PROBE_SLOTS 512
#define PROBE_CUT_MS 3000
static struct probe_slot { int used, fd, rid, rdma; uint64_t t0, cut; } probe_tab[PROBE_SLOTS];
static pthread_mutex_t probe_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_once_t probe_once = PTHREAD_ONCE_INIT;

static uint64_t probe_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000 + (uint64_t)t.tv_nsec / 1000000;
}

static void *probe_watch(void *arg)
{
    (void)arg;
    for (;;) {
        usleep(100000);
        pthread_mutex_lock(&probe_mu);
        for (int i = 0; i < PROBE_SLOTS; i++) {
            struct probe_slot *s = &probe_tab[i];
            uint64_t now = probe_ms();
            if (!s->used || s->cut || now - s->t0 < PROBE_CUT_MS)
                continue;
            s->cut = now;
            efs_telemetry_log(0, "raft-host: probe-cut to=%d rdma=%d fd=%d waited_ms=%llu\\n",
                    s->rid, s->rdma, s->fd, (unsigned long long)(now - s->t0));
            shutdown(s->fd, SHUT_RDWR);
        }
        pthread_mutex_unlock(&probe_mu);
    }
    return NULL;
}

static void probe_start(void)
{
    pthread_t t;
    if (!pthread_create(&t, NULL, probe_watch, NULL))
        pthread_detach(t);
}

static int probe_add(int fd, int rid, int rdma)
{
    int i;
    pthread_once(&probe_once, probe_start);
    pthread_mutex_lock(&probe_mu);
    for (i = 0; i < PROBE_SLOTS && probe_tab[i].used; i++)
        ;
    if (i < PROBE_SLOTS)
        probe_tab[i] = (struct probe_slot){1, fd, rid, rdma, probe_ms(), 0};
    pthread_mutex_unlock(&probe_mu);
    return i < PROBE_SLOTS ? i : -1;
}

/* Take the slot out before the conn is released or dropped, so the fd cannot be shut after reuse. */
static struct probe_slot probe_del(int i)
{
    struct probe_slot s = {0};
    if (i >= 0) {
        pthread_mutex_lock(&probe_mu);
        s = probe_tab[i];
        probe_tab[i].used = 0;
        pthread_mutex_unlock(&probe_mu);
    }
    return s;
}

static int host_rpc_submit(struct efs_raft_host *h, int rid, uint8_t group,''')

replace_once('''    if (efs_conn_send_msg(pc, EFS_MSG_RAFT_MKFS, payload, plen) != 0) {
        server_peer_conn_drop(host, port, pc);
        rc = EFS_ERR_IO;
        goto out;
    }
    if (efs_conn_recv_msg(pc, &rtype, &reply, &rlen) != 0 ||
        rtype != EFS_MSG_RAFT_MKFS_REPLY || rlen < sizeof(*rep)) {
        free(reply);
        server_peer_conn_drop(host, port, pc);
        rc = EFS_ERR_IO;
        goto out;
    }
''', '''    {
        int slot = io_ms == EFS_IO_TIMEOUT_MS ? probe_add(pc->fd, rid, pc->rc != NULL) : -1;
        int sent = efs_conn_send_msg(pc, EFS_MSG_RAFT_MKFS, payload, plen);
        int got = sent ? sent : efs_conn_recv_msg(pc, &rtype, &reply, &rlen);
        uint64_t back = probe_ms();
        struct probe_slot s = probe_del(slot);
        int bad = got != 0 || rtype != EFS_MSG_RAFT_MKFS_REPLY || rlen < sizeof(*rep);
        if (bad || s.cut) {
            uint64_t d0 = probe_ms();
            server_peer_conn_drop(host, port, pc);
            if (s.cut)
                efs_telemetry_log(0, "raft-host: probe-done to=%d rdma=%d rc=%d ms=%llu after_cut_ms=%llu drop_ms=%llu\\n",
                        s.rid, s.rdma, got, (unsigned long long)(back - s.t0), (unsigned long long)(back - s.cut),
                        (unsigned long long)(probe_ms() - d0));
            if (bad) {
                free(reply);
                rc = EFS_ERR_IO;
                goto out;
            }
            memcpy(rep, reply, sizeof(*rep));
            free(reply);
            goto out;
        }
    }
''')
path.write_text(text)
