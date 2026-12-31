/* K504: an I/O error on the first data drive must not refuse every upload while
 * other drives are healthy. Every drive call is a double; no drive is touched. */
#include "../src/server/server_internal.h"
#include "efs/checksum.h"
#include <assert.h>
#include <errno.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

struct k504_file { char path[512]; uint8_t data[128]; size_t len; int used, dir; };
static struct k504_file files[128];
static int fds[32];
static unsigned failed_drives, injected;

static int drive_of(const char *p)
{
    int d = -1;
    if (sscanf(p, "/k504/d%d/", &d) != 1 && sscanf(p, "/k504/d%d", &d) != 1) {
        fprintf(stderr, "K504: unexpected path %s\n", p);
        abort();
    }
    return d;
}
static int bad(const char *p)
{
    int d = drive_of(p);
    if (failed_drives & (1u << d)) { injected++; errno = EIO; return 1; }
    return 0;
}
static int find_file(const char *p)
{
    for (int i = 0; i < 128; i++)
        if (files[i].used && !strcmp(files[i].path, p)) return i;
    return -1;
}
static int add_file(const char *p, int dir)
{
    for (int i = 0; i < 128; i++) if (!files[i].used) {
        memset(&files[i], 0, sizeof(files[i]));
        snprintf(files[i].path, sizeof(files[i].path), "%s", p);
        files[i].used = 1; files[i].dir = dir;
        return i;
    }
    abort();
}
static int new_fd(int i)
{
    for (int f = 0; f < 32; f++) if (fds[f] < 0) { fds[f] = i; return f + 100; }
    abort();
}
static struct k504_file *of_fd(int fd)
{
    assert(fd >= 100 && fd < 132 && fds[fd - 100] >= 0);
    return &files[fds[fd - 100]];
}
static int k_open(const char *p, int flags, ...)
{
    (void)flags;
    if (bad(p)) return -1;
    int i = find_file(p);
    if (i < 0) { errno = ENOENT; return -1; }
    return new_fd(i);
}
static int k_fstat(int fd, struct stat *st)
{
    struct k504_file *f = of_fd(fd);
    if (bad(f->path)) return -1;
    memset(st, 0, sizeof(*st));
    st->st_mode = f->dir ? S_IFDIR | 0755 : S_IFREG | 0644;
    st->st_size = (off_t)f->len;
    return 0;
}
static ssize_t k_pread(int fd, void *b, size_t n, off_t off)
{
    struct k504_file *f = of_fd(fd);
    if (bad(f->path)) return -1;
    if ((size_t)off >= f->len) return 0;
    if (n > f->len - (size_t)off) n = f->len - (size_t)off;
    memcpy(b, f->data + off, n);
    return (ssize_t)n;
}
static ssize_t k_write(int fd, const void *b, size_t n)
{
    struct k504_file *f = of_fd(fd);
    if (bad(f->path)) return -1;
    assert(f->len + n <= sizeof(f->data));
    memcpy(f->data + f->len, b, n); f->len += n;
    return (ssize_t)n;
}
static int k_close(int fd) { (void)of_fd(fd); fds[fd - 100] = -1; return 0; }
static int k_fsync(int fd) { return bad(of_fd(fd)->path) ? -1 : 0; }
static int k_fcntl(int fd, int cmd, ...) { (void)of_fd(fd); (void)cmd; return 0; }
static int k_mkdir(const char *p, mode_t m)
{
    (void)m;
    if (bad(p)) return -1;
    if (find_file(p) >= 0) { errno = EEXIST; return -1; }
    add_file(p, 1); return 0;
}
static int k_mkstemp(char *p)
{
    static unsigned serial;
    if (bad(p)) return -1;
    size_t n = strlen(p);
    snprintf(p + n - 2, 3, "%02u", serial++ % 100);
    return new_fd(add_file(p, 0));
}
static int k_rename(const char *a, const char *b)
{
    if (bad(a) || bad(b)) return -1;
    int i = find_file(a), j = find_file(b);
    if (i < 0) { errno = ENOENT; return -1; }
    if (j >= 0) files[j].used = 0;
    snprintf(files[i].path, sizeof(files[i].path), "%s", b);
    return 0;
}
static int k_unlink(const char *p)
{
    if (bad(p)) return -1;
    int i = find_file(p);
    if (i < 0) { errno = ENOENT; return -1; }
    files[i].used = 0; return 0;
}
static DIR *k_opendir(const char *p)
{
    if (bad(p)) return NULL;
    errno = ENOENT; return NULL; /* left-over stream records do not affect later admissions here */
}
#define open k_open
#define fstat k_fstat
#define pread k_pread
#define write k_write
#define close k_close
#define fsync k_fsync
#define fcntl k_fcntl
#define mkdir k_mkdir
#define mkstemp k_mkstemp
#define rename k_rename
#define unlink k_unlink
#define opendir k_opendir
#include "../src/server/put_fence.c"
#undef open
#undef fstat
#undef pread
#undef write
#undef close
#undef fsync
#undef fcntl
#undef mkdir
#undef mkstemp
#undef rename
#undef unlink
#undef opendir

static struct efsd_server s;
static const uint8_t uuid[16] = {5, 0, 4, 1};

static int upload(uint32_t epoch, uint64_t seq)
{
    struct efs_put_storage_guard g = {0};
    int rc = server_put_stream_begin(&s, uuid, epoch, 3, seq, &g);
    if (rc == EFS_OK) server_put_session_end(&g);
    else assert(!g.locked);
    return rc;
}
static void expect(const char *name, int got, int want, int *fails)
{
    fprintf(stderr, "K504 %s: rc=%d, expected %d%s\n", name, got, want, got == want ? "" : " FAIL");
    if (got != want) (*fails)++;
}
static void run(unsigned n)
{
    int fails = 0;
    for (unsigned i = 0; i < 32; i++) fds[i] = -1;
    s.id = 1; s.storage_path_count = 4;
    for (unsigned d = 0; d < 4; d++) {
        snprintf(s.storage_paths[d], sizeof(s.storage_paths[d]), "/k504/d%u", d);
        add_file(s.storage_paths[d], 1);
    }
    strcpy(s.storage_path, s.storage_paths[0]);
    assert(upload(1, 1) == EFS_OK);
    if (n == 1) {
        failed_drives = 1u << 1;
        expect("second drive EIO", upload(1, 2), EFS_OK, &fails);
    } else if (n == 2) {
        failed_drives = 1u;
        expect("first drive EIO, other three healthy", upload(1, 2), EFS_OK, &fails);
        assert(injected > 0);
    } else if (n == 3) {
        assert(server_put_session_fence(&s, uuid, 2) == EFS_OK);
        assert(server_put_stream_seal(&s, uuid, 2, 3, 5) == EFS_OK);
        failed_drives = 1u;
        expect("first drive EIO, current session", upload(2, 6), EFS_OK, &fails);
        int old_session = upload(1, 6), old_stream = upload(2, 5);
        fprintf(stderr, "K504 first drive EIO: revoked session rc=%d, retired stream rc=%d\n", old_session, old_stream);
        if (old_session == EFS_OK || old_stream == EFS_OK) fails++;
        assert(injected > 0);
    } else if (n == 4) {
        failed_drives = 0xfu;
        expect("every drive EIO", upload(1, 2), EFS_ERR_IO, &fails);
    } else {
        expect("healthy", upload(1, 2), EFS_OK, &fails);
    }
    fflush(stderr);
    _exit(fails ? 1 : 0);
}
int main(void)
{
    int failed = 0;
    for (unsigned n = 0; n < 5; n++) {
        fflush(NULL);
        pid_t p = fork();
        assert(p >= 0);
        if (p == 0) run(n);
        int st = 0;
        assert(waitpid(p, &st, 0) == p);
        if (!WIFEXITED(st) || WEXITSTATUS(st) != 0) failed = 1;
    }
    if (!failed) puts("K504: uploads continue with the first data drive in EIO PASS");
    return failed;
}
