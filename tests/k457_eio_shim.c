/* K457 cells: LD_PRELOAD shim for efsd. While the file $EFS_EIO_ARM exists, access(), open() and mkdir() of a path
 * under $EFS_EIO_ROOT fail with EIO, as on a store root whose file system errors. Everything else passes through. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

static int failing(const char *path)
{
    const char *root = getenv("EFS_EIO_ROOT"), *arm = getenv("EFS_EIO_ARM");
    if (!root || !arm || !path || strncmp(path, root, strlen(root)) || path[strlen(root)] != '/')
        return 0;
    return syscall(SYS_faccessat, AT_FDCWD, arm, F_OK) == 0;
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
