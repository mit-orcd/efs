# private print for the K473 no-pause count (head only): reads that met an open upload window of their chunk, and of
# those the ones the writer's cache could not serve (the wait devel fails in). Totals at exit of the mount.
p = 'src/client/read.c'
s = open(p).read()
def sub(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)
sub('static int read_wait_misses(efs_ino_t ino, uint64_t offset, size_t size)\n{',
    '''static unsigned long long k473_open, k473_miss;
__attribute__((destructor)) static void k473_report(void)
{
    fprintf(stderr, "k473-count beside_window=%llu cache_miss=%llu\\n", k473_open, k473_miss);
}
static int read_wait_misses(efs_ino_t ino, uint64_t offset, size_t size)
{''')
sub('        if (put_win_open_in(ino, ci, ci) && efs_dcache_probe_mark(ino, ci, off, len, &mark)) {\n',
    '''        const int k473_o = put_win_open_in(ino, ci, ci);
        if (k473_o)
            __atomic_add_fetch(&k473_open, 1, __ATOMIC_RELAXED);
        if (k473_o && efs_dcache_probe_mark(ino, ci, off, len, &mark)) {
            __atomic_add_fetch(&k473_miss, 1, __ATOMIC_RELAXED);
''')
open(p, 'w').write(s)
