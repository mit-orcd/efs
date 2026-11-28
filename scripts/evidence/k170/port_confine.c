/* LD_PRELOAD for a shared test host: every TCP and UDP bind() of the process stays inside
 * PORTCONF_LO..PORTCONF_HI. Port 0 takes a free port of the range; any other port outside it is refused
 * with EACCES. Each bind is appended to PORTCONF_LOG as "pid program asked bound errno", followed by the
 * command line when it failed. Outgoing connections that never call bind() keep the kernel's source ports,
 * and a process that does not load this library is not confined.
 *
 *   gcc -shared -fPIC -O2 -Wall -Werror -o port_confine.so port_confine.c -ldl
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static void note(unsigned asked, unsigned bound, int err)
{
    const char *path = getenv("PORTCONF_LOG");
    char line[400], cmd[220] = "";
    int n, fd;
    if (!path || (fd = open(path, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0600)) < 0)
        return;
    if (err) {
        int c = open("/proc/self/cmdline", O_RDONLY | O_CLOEXEC);
        ssize_t got = c < 0 ? 0 : read(c, cmd, sizeof(cmd) - 1);
        for (ssize_t i = 0; i + 1 < got; i++)
            if (!cmd[i] || cmd[i] == '\n')
                cmd[i] = ' ';
        if (c >= 0)
            close(c);
    }
    n = snprintf(line, sizeof(line), "%d %s %u %u %d%s%s\n", (int)getpid(), program_invocation_short_name,
                 asked, bound, err, err ? " " : "", cmd);
    if (n > 0 && write(fd, line, (size_t)n) < 0) { /* the log is evidence, not a failure of the test */ }
    close(fd);
}

int bind(int fd, const struct sockaddr *sa, socklen_t len)
{
    static int (*real)(int, const struct sockaddr *, socklen_t);
    static unsigned next;
    const char *lo_s = getenv("PORTCONF_LO"), *hi_s = getenv("PORTCONF_HI");
    /* a child started with a scrubbed environment keeps the range it was built for */
    unsigned lo = lo_s ? (unsigned)atoi(lo_s) : 18700, hi = hi_s ? (unsigned)atoi(hi_s) : 18799;
    struct sockaddr_storage copy;
    in_port_t *port;
    int rc, err;

    if (!real)
        real = (int (*)(int, const struct sockaddr *, socklen_t))dlsym(RTLD_NEXT, "bind");
    if (!sa || len > sizeof(copy) || (sa->sa_family != AF_INET && sa->sa_family != AF_INET6))
        return real(fd, sa, len);
    memcpy(&copy, sa, len);
    port = sa->sa_family == AF_INET ? &((struct sockaddr_in *)&copy)->sin_port
                                    : &((struct sockaddr_in6 *)&copy)->sin6_port;
    unsigned asked = ntohs(*port);
    if (asked) {
        if (asked < lo || asked > hi) {
            note(asked, 0, EACCES);
            errno = EACCES;
            return -1;
        }
        rc = real(fd, sa, len);
        err = rc ? errno : 0;
        note(asked, rc ? 0 : asked, err);
        errno = err;
        return rc;
    }
    /* Port 0 means "one nobody holds": with SO_REUSEADDR set, an explicit port would also be given to a
     * socket beside another one's bound, not yet listening, port. */
    int reuse = 0, off = 0;
    socklen_t rlen = sizeof(reuse);
    if (getsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &reuse, &rlen))
        reuse = 0;
    if (reuse)
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &off, sizeof(off));
    unsigned span = hi - lo + 1, start = (unsigned)getpid() * 7u + __atomic_fetch_add(&next, 1, __ATOMIC_RELAXED);
    rc = -1;
    err = EADDRINUSE;
    for (unsigned i = 0; i < span; i++) {
        unsigned p = lo + (start + i) % span;
        *port = htons((uint16_t)p);
        rc = real(fd, (struct sockaddr *)&copy, len);
        err = rc ? errno : 0;
        if (!rc || err != EADDRINUSE) {
            note(0, rc ? 0 : p, err);
            break;
        }
        if (i + 1 == span)
            note(0, 0, err);
    }
    if (reuse)
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));
    errno = err;
    return rc;
}
