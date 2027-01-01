"""Time admission at a complete frame in handler.c. Disposable trees only.

The efsd process emits admit-server.tsv in its private cwd at clean exit.
Use EFS_T1_NO_PROFILE=1 in the efsd environment to disable this probe.
server_ns includes submit_ns. send_ns starts at the server_ns endpoint and
can overlap client receive. Do not add send_ns to the server partition.
"""
from pathlib import Path

HELPERS = r'''
#include "efs/byteorder.h"
#include "efs/put_ticket.h"

/* One slot per exchange, not per ticket.  The highest-volume test writes
 * 196608 tickets per leg.  No formatting or disk I/O in the request path. */
#define ADMIT_SERVER_CAP 262144u
struct admit_server_sample {
    uint64_t server_ns, submit_ns, send_ns;
    unsigned char id[28]; /* uuid, session epoch, sequence in wire byte order */
    int rc;
    uint8_t n, group, member, valid;
};
static struct admit_server_sample admit_server_rows[ADMIT_SERVER_CAP];
static unsigned admit_server_count;
static int admit_server_enabled, admit_server_active;

__attribute__((constructor)) static void admit_server_init(void)
{
    const char *off = getenv("EFS_T1_NO_PROFILE");
    admit_server_enabled = !off || strcmp(off, "1") != 0;
}

static inline uint64_t admit_server_now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + ts.tv_nsec;
}

static inline int admit_server_match(const uint8_t *p, uint32_t len)
{
    if (!p || len < 2) return 0;
    if (p[1] == EFS_MD_CMD_PUT_TICKET_ADMIT)
        return len == 2 + EFS_PUT_TICKET_WIRE_LEN;
    if (p[1] != EFS_MD_CMD_PUT_TICKET_ADMIT_BATCH || len < 4) return 0;
    uint32_t n = efs_load_be16(p + 2);
    return n >= 2 && n <= EFS_PUT_TICKET_BATCH_MAX &&
           len == 4 + n * EFS_PUT_TICKET_WIRE_LEN;
}

/* The dispatcher still owns the request frame at this point. */
static void admit_server_add(const uint8_t *p, int member, int rc,
                             uint64_t server_ns, uint64_t submit_ns, uint64_t send_ns)
{
    unsigned i = __atomic_fetch_add(&admit_server_count, 1, __ATOMIC_RELAXED);
    if (i >= ADMIT_SERVER_CAP) return;
    struct admit_server_sample *r = admit_server_rows + i;
    int batch = p[1] == EFS_MD_CMD_PUT_TICKET_ADMIT_BATCH;
    memcpy(r->id, p + (batch ? 4 : 2), sizeof(r->id));
    r->group = p[0];
    r->n = batch ? efs_load_be16(p + 2) : 1;
    r->member = !!member;
    r->rc = rc;
    r->server_ns = server_ns;
    r->submit_ns = submit_ns;
    r->send_ns = send_ns;
    __atomic_store_n(&r->valid, 1, __ATOMIC_RELEASE);
}

__attribute__((destructor)) static void admit_server_dump(void)
{
    if (!__atomic_load_n(&admit_server_active, __ATOMIC_ACQUIRE)) return;
    FILE *f = fopen("admit-server.tsv", "wx");
    if (!f) {
        perror("admit-server.tsv");
        return;
    }
    unsigned n = __atomic_load_n(&admit_server_count, __ATOMIC_ACQUIRE);
    fputs("uuid\tepoch\tseq\tn\tgroup\tmember\trc\tserver_ns\tsubmit_ns\tsend_ns\n", f);
    if (n > ADMIT_SERVER_CAP) fprintf(f, "overflow\t%u\n", n);
    for (unsigned i = 0; i < n && i < ADMIT_SERVER_CAP; i++) {
        const struct admit_server_sample *r = admit_server_rows + i;
        if (!__atomic_load_n(&r->valid, __ATOMIC_ACQUIRE)) {
            fprintf(f, "unfinished\t%u\n", i);
            continue;
        }
        fprintf(f, "%016llx%016llx\t%u\t%llu\t%u\t%u\t%u\t%d\t%llu\t%llu\t%llu\n",
                (unsigned long long)efs_load_be64(r->id),
                (unsigned long long)efs_load_be64(r->id + 8),
                (unsigned)efs_load_be32(r->id + 16),
                (unsigned long long)efs_load_be64(r->id + 20),
                (unsigned)r->n, (unsigned)r->group, (unsigned)r->member, r->rc,
                (unsigned long long)r->server_ns, (unsigned long long)r->submit_ns,
                (unsigned long long)r->send_ns);
    }
    if (ferror(f)) fprintf(stderr, "admit-server.tsv: write failed\n");
    if (fclose(f) != 0) perror("admit-server.tsv close");
}
'''

def patch(text):
    def change(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise ValueError('server timing anchor changed: ' + old[:75])
        text = text.replace(old, new)

    anchor = 'void server_handle_conn(struct efs_conn *conn)\n{'
    change(anchor, HELPERS + '\n' + anchor + '''
    if (admit_server_enabled)
        __atomic_store_n(&admit_server_active, 1, __ATOMIC_RELEASE);''')
    anchor = '        /* W133: nothing but the declaration itself and HEARTBEAT is served'
    change(anchor, '''        uint64_t admit_arrival = 0;
        if (admit_server_enabled && type == EFS_MSG_RAFT_MKFS) {
            uint64_t now = admit_server_now();
            if (admit_server_match(payload, payload_len)) admit_arrival = now;
        }

''' + anchor)
    change('''            if (payload_len >= 1)
                server_raft_host_submit(payload, payload_len, &r);
            else
                server_raft_host_mkfs(&r);''', '''            uint64_t admit_elapsed = 0;
            if (payload_len >= 1) {
                uint64_t begin = admit_arrival ? admit_server_now() : 0;
                server_raft_host_submit(payload, payload_len, &r);
                if (admit_arrival) admit_elapsed = admit_server_now() - begin;
            } else
                server_raft_host_mkfs(&r);''')
    send = '            efs_conn_send_msg(conn, EFS_MSG_RAFT_MKFS_REPLY, &r, sizeof(r));'
    change(send, '''            uint64_t admit_reply = admit_arrival ? admit_server_now() : 0;
''' + send + '''
            if (admit_arrival) {
                uint64_t sent = admit_server_now();
                admit_server_add(payload, decl.server, r.rc, admit_reply - admit_arrival,
                                 admit_elapsed, sent - admit_reply);
            }''')
    return text


def main():
    if Path('.git').exists():
        raise RuntimeError('Use an unpacked source tree')
    path = Path('src/server/handler.c')
    path.write_text(patch(path.read_text()))


if __name__ == '__main__':
    main()
