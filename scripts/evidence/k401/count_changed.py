# K401: run in a tree root: throwaway hit counters in every function of src/ the branch changed; never committed there.
import re
FUNCS = {'src/client/read.c': '''client_read_run efs_client_prefetch_open efs_client_read_refs efs_rdcache_copy efs_rdcache_get
    efs_rdcache_pin efs_read_seq_request get_job_run get_pool_run_budgeted get_pool_shard get_pool_try_submit map_asked_done
    map_asked_slot maybe_prefetch prefetch_ahead rdcache_acquire rdcache_exact rdcache_put_inner rdcache_steal_body
    read_ahead_group seq_note shared_read_round'''.split(),
         'src/client/efs_fuse/ll_run.c': ['ll_read'],
         'src/client/efs_fuse/support.c': ['efs_file_close', 'efs_file_open', 'virtual_file_open']}
names = []
for path, funcs in FUNCS.items():
    L = open(path).read().split('\n')
    for f in funcs:
        for i, l in enumerate(L):
            if re.match(r'^[A-Za-z_].*\b%s\(' % f, l):
                j = i
                while not (L[j].rstrip().endswith('{') or L[j].rstrip().endswith(';')): j += 1
                if L[j].rstrip().endswith('{'): break
        else:
            raise SystemExit('no body: ' + f)
        L.insert(j + 1, '    __atomic_add_fetch(&k401_n[%d], 1, __ATOMIC_RELAXED); /* %s */' % (len(names), f))
        names.append(f)
    # the declaration goes after the last #include
    k = max(i for i, l in enumerate(L) if l.startswith('#include'))
    L.insert(k + 1, 'extern unsigned long k401_n[64];')
    open(path, 'w').write('\n'.join(L))
with open('src/client/read.c', 'a') as out:
    out.write('''
#include <signal.h>
#include <unistd.h>
unsigned long k401_n[64];
static const char *k401_names[] = {%s};
static void k401_reset(int s) { (void)s; for (int i = 0; i < 64; i++) __atomic_store_n(&k401_n[i], 0, __ATOMIC_RELAXED); }
static void k401_print(int s)
{
    char b[4096]; int n = snprintf(b, sizeof(b), "K401C"); (void)s;
    for (int i = 0; i < %d; i++)
        n += snprintf(b + n, sizeof(b) - n, " %%s=%%lu", k401_names[i], __atomic_load_n(&k401_n[i], __ATOMIC_RELAXED));
    b[n++] = '\\n';
    if (write(2, b, n) < 0) return;
}
__attribute__((constructor)) static void k401_init(void) { signal(SIGRTMIN + 5, k401_reset); signal(SIGRTMIN + 6, k401_print); }
''' % (', '.join('"%s"' % n for n in names), len(names)))
# the cell's driver: count over the timed loop, then a read loop as the positive control
p = 'scripts/evidence/task-gb/same_chunk_writers.py'
s = open(p).read()
def sub(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)
sub('        t0 = time.monotonic()\n        th = [', '        k401(mounts, 5)\n        t0 = time.monotonic()\n        th = [')
sub('        el = time.monotonic() - t0\n', '''        el = time.monotonic() - t0
        k401(mounts, 6, 'timed-loop')
''')
sub('        oks = sum(r[\'ok\'] for r in res)\n', '''        big = paths[0].with_name('ctl')
        fd = os.open(big, os.O_WRONLY | os.O_CREAT, 0o644)
        for i in range(64): os.pwrite(fd, bytes([i]) * CS, i * CS)
        os.fsync(fd); os.close(fd)
        def rd(path, step):
            r = os.open(path, os.O_RDONLY)
            off = 0
            while os.pread(r, step, off): off += step
            os.close(r)
        k401(mounts, 5)
        for step in (32768, CS): rd(paths[1].with_name('ctl'), step); rd(paths[1].with_name('ctl'), step)
        k401(mounts, 6, 'control-read')
        w = os.open(big, os.O_WRONLY)  # open for writing on the other mount: the shared read path
        os.pwrite(w, b'x' * CS, 0)
        k401(mounts, 5)
        rd(paths[1].with_name('ctl'), 32768)
        k401(mounts, 6, 'control-shared-read')
        os.close(w)
        oks = sum(r['ok'] for r in res)
''')
sub('def main(argv):', '''def k401(mounts, n, label=None):
    import signal
    time.sleep(0.3)
    for m in mounts:
        os.kill(m.p.pid, signal.SIGRTMIN + n)
    time.sleep(0.3)
    if label:
        for m in mounts:
            last = [l for l in m.logp.read_text(errors='replace').split('\\n') if l.startswith('K401C')][-1]
            print('COUNT', label, m.logp.name, last[6:], flush=True)


def main(argv):''')
open(p, 'w').write(s)
print('counters in', len(names), 'functions')
