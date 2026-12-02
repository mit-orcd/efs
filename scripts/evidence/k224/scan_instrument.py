#!/usr/bin/env python3
"""K224 reader-completeness scan, never committed: in a scratch tree, every low-level access to the client's local
table (row, inode index, name index, chunk index, alias index) by a thread that holds neither g_client.idx_mu nor all
directory stripes logs its call chain once ("K224-UNLOCKED <what> bt <addresses>")."""
from pathlib import Path


def rep(path, old, new, count=1):
    p = Path(path)
    s = p.read_text()
    assert s.count(old) == count, (path, old, s.count(old))
    p.write_text(s.replace(old, new))


M = 'src/meta/metadata.c'
HOOK = r'''
#include <execinfo.h>
#include <fcntl.h>
#include <unistd.h>
extern int k224_safe(void) __attribute__((weak));
extern struct efs_export *k224_client_ex(void) __attribute__((weak));
extern char __executable_start[];
static void k224_check(const struct efs_export *ex, const char *what)
{
    static uint64_t seen[4096];
    static int nseen;
    if (!k224_safe || !ex || (ex->owner ? ex->owner : ex) != k224_client_ex() || k224_safe())
        return;
    void *bt[14];
    int n = backtrace(bt, 14), i;
    uint64_t h = 1469598103934665603ull;
    for (i = 0; i < n; i++)
        h = (h ^ (uintptr_t)bt[i]) * 1099511628211ull;
    int have = __atomic_load_n(&nseen, __ATOMIC_RELAXED);
    for (i = 0; i < have && i < 4096; i++)
        if (__atomic_load_n(&seen[i], __ATOMIC_RELAXED) == h)
            return;
    int at = __atomic_fetch_add(&nseen, 1, __ATOMIC_RELAXED);
    if (at >= 4096)
        return;
    __atomic_store_n(&seen[at], h, __ATOMIC_RELAXED);
    char line[512];
    int len = snprintf(line, sizeof(line), "K224-UNLOCKED %s bt", what);
    for (i = 0; i < n && len < 480; i++)
        len += snprintf(line + len, sizeof(line) - (size_t)len, " %#lx", (unsigned long)((char *)bt[i] - __executable_start));
    /* the tests run several client binaries: keep this one, to name the addresses against it */
    static int kept;
    if (!__atomic_exchange_n(&kept, 1, __ATOMIC_RELAXED)) {
        char self[64], to[96], buf[65536];
        snprintf(self, sizeof(self), "/proc/%d/exe", (int)getpid());
        snprintf(to, sizeof(to), "/tmp/efs-k224-bins/%d", (int)getpid());
        int in = open(self, O_RDONLY), out = open(to, O_WRONLY | O_CREAT | O_TRUNC, 0600);
        ssize_t got;
        while (in >= 0 && out >= 0 && (got = read(in, buf, sizeof(buf))) > 0)
            if (write(out, buf, (size_t)got) != got)
                break;
        if (in >= 0)
            close(in);
        if (out >= 0)
            close(out);
    }
    int fd = open("/tmp/efs-k224-chains", O_WRONLY | O_APPEND | O_CREAT, 0600);
    if (fd >= 0) {
        dprintf(fd, "%s test=%s pid=%d\n", line, getenv("K224_TEST"), (int)getpid());
        close(fd);
    }
}

static int inode_ensure_cap(struct efs_export *ex, uint64_t need)
{'''
rep(M, '\nstatic int inode_ensure_cap(struct efs_export *ex, uint64_t need)\n{', HOOK)


def hook(signature_start, what):
    """Insert the check as the first statement of the function definition that starts with signature_start."""
    p = Path(M)
    s = p.read_text()
    at = 0
    while True:
        at = s.index('\n' + signature_start, at + 1)
        brace, semi = s.index('{', at), s.index(';', at)
        if brace < semi:
            break
    p.write_text(s[:brace + 1] + '\n    k224_check(ex, "%s");' % what + s[brace + 1:])


hook('static struct efs_inode_mem *inode_at(', 'row')
hook('static struct efs_inode_mem *inode_ptr(', 'inode')
hook('static int name_idx_get(', 'name')
hook('static int chunk_idx_get(', 'chunk')
rep(M, '        idx_get(ex->alias_keys,', '        (k224_check(ex, "alias"), 0) || idx_get(ex->alias_keys,')

Path('src/client/ops.c').open('a').write('''
#include <sys/syscall.h>
int k224_safe(void);
struct efs_export *k224_client_ex(void);
int k224_safe(void)
{
    static __thread int tid;
    if (!tid)
        tid = (int)syscall(SYS_gettid);
    if (__atomic_load_n(&g_client.idx_mu.__data.__owner, __ATOMIC_RELAXED) == tid)
        return 1;
    for (int i = 0; i < EFS_DIR_LOCKS; i++)
        if (!t_dir_held[i])
            return 0;
    return 1;
}
struct efs_export *k224_client_ex(void) { return &g_client.export; }
''')
print('instrumented')
