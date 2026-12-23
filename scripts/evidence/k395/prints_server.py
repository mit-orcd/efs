import sys
def sub(p,a,b):
    s=open(p).read(); assert s.count(a)==1,(p,a); open(p,'w').write(s.replace(a,b))
sub('src/server/server_internal.h','#define EFS_SERVER_MAX_CONNS 4096','#define EFS_SERVER_MAX_CONNS 128')
sub('src/server/peer_pool.c',"""    if (efs_conn_declare_server(nc) != EFS_OK) {
""","""    if (efs_conn_declare_server(nc) != EFS_OK) {
        struct sockaddr_in la;
        socklen_t ll = sizeof(la);
        if (!getsockname(fd, (struct sockaddr *)&la, &ll))
            efs_telemetry_log(0, "K395DIALFAIL port=%u peer=%s:%u\\n", ntohs(la.sin_port), host, port);
""")
if sys.argv[1] == 'branch':
    sub('src/server/efsd.c',"""static int wait_add(int fd)
{""","""static void k395_close(int fd, const char *why)
{
    struct sockaddr_in pa;
    socklen_t pl = sizeof(pa);
    if (!getpeername(fd, (struct sockaddr *)&pa, &pl))
        efs_telemetry_log(0, "K395CLOSE reason=%s port=%u\\n", why, ntohs(pa.sin_port));
}

static int wait_add(int fd)
{""")
    sub('src/server/efsd.c',"""    close(fd);
    accept_starved_set(STARVED_CAP, "connection cap");
}""","""    k395_close(fd, "notmember");
    close(fd);
    accept_starved_set(STARVED_CAP, "connection cap");
}""")
    sub('src/server/efsd.c',"""            close(g_wait[i].fd);
            wait_drop(i);""","""            k395_close(g_wait[i].fd, "expired");
            close(g_wait[i].fd);
            wait_drop(i);""")
    sub('src/server/efsd.c',"""            if (!wait_add(fd)) {
                close(fd);""","""            if (!wait_add(fd)) {
                k395_close(fd, "full");
                close(fd);""")
