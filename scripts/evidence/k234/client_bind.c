/* K234 test shim, LD_PRELOAD into efs-fuse only (never into the members): a connect() from an unbound AF_INET
 * socket to 127.0.0.0/8 first binds the socket to 127.0.0.9 (port 0), so tc can match the client's packets by
 * source or destination address (addr_netem.sh). Build: cc -shared -fPIC -O2 -o client_bind.so client_bind.c -ldl */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <netinet/in.h>
#include <string.h>
#include <sys/socket.h>
#ifndef IP_BIND_ADDRESS_NO_PORT
#define IP_BIND_ADDRESS_NO_PORT 24
#endif

int connect(int fd, const struct sockaddr *addr, socklen_t len) {
    static int (*real)(int, const struct sockaddr *, socklen_t);
    if (!real)
        real = (int (*)(int, const struct sockaddr *, socklen_t))dlsym(RTLD_NEXT, "connect");
    if (addr && addr->sa_family == AF_INET && len >= sizeof(struct sockaddr_in) &&
        (ntohl(((const struct sockaddr_in *)addr)->sin_addr.s_addr) >> 24) == 127) {
        struct sockaddr_in me;
        socklen_t ml = sizeof me;
        if (getsockname(fd, (struct sockaddr *)&me, &ml) == 0 && me.sin_family == AF_INET &&
            me.sin_addr.s_addr == htonl(INADDR_ANY) && me.sin_port == 0) {
            struct sockaddr_in src;
            int one = 1;
            memset(&src, 0, sizeof src);
            src.sin_family = AF_INET;
            src.sin_addr.s_addr = htonl(0x7f000009); /* 127.0.0.9 */
            setsockopt(fd, IPPROTO_IP, IP_BIND_ADDRESS_NO_PORT, &one, sizeof one);
            if (bind(fd, (struct sockaddr *)&src, sizeof src) != 0)
                return -1;
        }
    }
    return real(fd, addr, len);
}
