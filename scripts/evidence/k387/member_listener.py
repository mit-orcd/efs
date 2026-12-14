#!/usr/bin/env python3
"""K387 M3 scratch proof (never for merge). Run in a clean devel tree.

member_listener.py lines     a line where a dial to a member fails: no TCP connect, or closed/silent at the declaration.
member_listener.py listener  the lines, plus a second listener for members at port + 5000, on its own accept thread:
                             not counted against EFS_SERVER_MAX_CONNS, and a declaration without the server flag is
                             closed. Members dial it; mounts and efs-mgmt keep the client port.
"""
import sys
from pathlib import Path


def edit(path, old, new, count=1):
    p = Path(path)
    s = p.read_text()
    assert s.count(old) == count, (path, old, s.count(old))
    p.write_text(s.replace(old, new))


mode = sys.argv[1]
assert mode in ('lines', 'listener')
P = 'src/server/peer_pool.c'
edit(P, '''    int fd = efs_connect_tcp(host, port);
    if (fd < 0)
        return NULL;''', '''    int fd = efs_connect_tcp(host, port);
    if (fd < 0) {
        static unsigned n;
        unsigned k = __atomic_add_fetch(&n, 1, __ATOMIC_RELAXED);
        if (k <= 20 || !(k % 100))
            efs_telemetry_log(0, "k387-peer connectfail port=%u errno=%d n=%u\\n", (unsigned)port, errno, k);
        return NULL;
    }''')
edit(P, '''    if (efs_conn_declare_server(nc) != EFS_OK) {''', '''    errno = 0;
    if (efs_conn_declare_server(nc) != EFS_OK) {
        static unsigned n;
        unsigned k = __atomic_add_fetch(&n, 1, __ATOMIC_RELAXED);
        if (k <= 20 || !(k % 100))
            efs_telemetry_log(0, "k387-peer declfail port=%u errno=%d n=%u\\n", (unsigned)port, errno, k);''')

if mode == 'listener':
    edit(P, 'int fd = efs_connect_tcp(host, port);\n    if (fd < 0) {', 'int fd = efs_connect_tcp(host, (uint16_t)(port + 5000));\n    if (fd < 0) {')
    E = 'src/server/efsd.c'
    edit(E, 'static int g_conn_fds[EFS_SERVER_MAX_CONNS];', 'static int g_conn_fds[2 * EFS_SERVER_MAX_CONNS];')
    edit(E, 'i < EFS_SERVER_MAX_CONNS; i++', 'i < 2 * EFS_SERVER_MAX_CONNS; i++', 3)
    edit(E, '''/* When the first SIGTERM/SIGINT arrived''', '''/* K387 scratch: the member listener. */
__thread int k387_member_conn;

static void *k387_member_thread(void *arg)
{
    int fd = (intptr_t)arg;
    efs_set_recv_timeout(fd, 0);
    efs_set_send_timeout(fd, EFS_IO_TIMEOUT_MS);
    efs_tcp_keepalive(fd);
    struct efs_conn *conn = efs_conn_wrap_tcp(fd, 1);
    if (conn) {
        k387_member_conn = 1;
        server_handle_conn(conn);
    }
    conn_unregister(fd);
    if (conn) {
        efs_conn_destroy(conn);
        server_handler_tls_cleanup();
    } else {
        close(fd);
    }
    return NULL;
}

static void *k387_member_accept(void *arg)
{
    int lfd = (intptr_t)arg;
    while (!server_stop_requested()) {
        struct pollfd p = {.fd = lfd, .events = POLLIN};
        if (poll(&p, 1, 250) <= 0)
            continue;
        int fd = accept(lfd, NULL, NULL);
        if (fd < 0) {
            usleep(10 * 1000);
            continue;
        }
        int flags = fcntl(fd, F_GETFL, 0);
        if (flags < 0 || fcntl(fd, F_SETFL, flags & ~O_NONBLOCK) < 0 || !conn_register(fd)) {
            close(fd);
            continue;
        }
        if (efsd_pthread_create_detached(k387_member_thread, (void *)(intptr_t)fd) != 0) {
            conn_unregister(fd);
            close(fd);
        }
    }
    close(lfd);
    return NULL;
}

/* When the first SIGTERM/SIGINT arrived''')
    edit(E, '''    /* K33: whom to say HELLO to.''', '''    {
        int lfd = efs_listen_tcp(server.addr, (uint16_t)(server.port + 5000), EFS_LISTEN_BACKLOG);
        if (lfd < 0 || efsd_pthread_create_detached(k387_member_accept, (void *)(intptr_t)lfd) != 0) {
            perror("k387 member listener");
            return 1;
        }
        efs_telemetry_log(0, "k387 member listener on port %u\\n", (unsigned)server.port + 5000u);
    }

    /* K33: whom to say HELLO to.''')
    H = 'src/server/handler.c'
    edit(H, 'void server_handle_conn(struct efs_conn *conn)', 'extern __thread int k387_member_conn;\n\nvoid server_handle_conn(struct efs_conn *conn)')
    edit(H, '''        if (gate == EFS_GATE_REFUSE)
            close_conn = 1;''', '''        if (gate == EFS_GATE_REFUSE)
            close_conn = 1;
        if (k387_member_conn && decl.declared && !decl.server) {
            efs_telemetry_log(0, "k387 member port: refused a declaration without the server flag\\n");
            close_conn = 1;
        }''')
print(f'k387 {mode} applied')
