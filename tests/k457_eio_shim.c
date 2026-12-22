/* K457 cells: LD_PRELOAD shim for efsd. While the file $EFS_EIO_ARM holds directories (one per line), access(), open() and mkdir()
 * of a path under it fail with EIO, as on a store root whose file system errors. Everything else passes through. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

static int failing(const char *path)
{
    const char *arm = getenv("EFS_EIO_ARM");
    char root[4096];
    if (!arm || !path)
        return 0;
    /* The arm file holds the failing root's path. Raw syscalls: open() below is this shim's own. */
    int fd = syscall(SYS_openat, AT_FDCWD, arm, O_RDONLY);
    if (fd < 0)
        return 0;
    ssize_t n = syscall(SYS_read, fd, root, sizeof(root) - 1);
    syscall(SYS_close, fd);
    if (n <= 0)
        return 0;
    root[n] = '\0';
    for (char *line = root; line && *line;) {   /* one failing directory per line */
        char *end = strchr(line, '\n');
        size_t len = end ? (size_t)(end - line) : strlen(line);
        if (len && !strncmp(path, line, len) && path[len] == '/') {
            dprintf(2, "k457-shim: EIO %s\n", path);   /* the daemon's log shows which calls met the bad root */
            return 1;
        }
        line = end ? end + 1 : NULL;
    }
    return 0;
}

int access(const char *path, int mode)
{
    if (failing(path)) { errno = EIO; return -1; }
    return syscall(SYS_faccessat, AT_FDCWD, path, mode);
}

#define OPEN_LIKE(name)                                                     \
    int name(const char *path, int flags, ...)                              \
    {                                                                       \
        static int (*real)(const char *, int, ...);                         \
        mode_t mode = 0;                                                    \
        if (flags & (O_CREAT | __O_TMPFILE)) {                              \
            va_list ap; va_start(ap, flags); mode = va_arg(ap, int); va_end(ap); \
        }                                                                   \
        if (failing(path)) { errno = EIO; return -1; }                      \
        if (!real) real = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, #name); \
        return real(path, flags, mode);                                     \
    }
OPEN_LIKE(open)
OPEN_LIKE(open64)

int mkdir(const char *path, mode_t mode)
{
    if (failing(path)) { errno = EIO; return -1; }
    return syscall(SYS_mkdirat, AT_FDCWD, path, mode);
}
