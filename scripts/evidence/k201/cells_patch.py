# scratch only, applied after trace_patch.py (argument 'assert': keep the test's own checks): force one chunk's state at the drop of the otrunc round
import sys
def sub(p, a, b):
    s = open(p).read()
    assert s.count(a) == 1, (p, a, s.count(a))
    open(p, 'w').write(s.replace(a, b))
w = 'src/client/write.c'
sub(w, "static uint32_t report_units_remark(const struct report_held *held, uint32_t nheld)\n{\n", r'''static char k201_mode[16];
static uint32_t k201_ci;
static void *k201_release(void *arg)
{
    efs_ino_t ino = (efs_ino_t)(uintptr_t)arg;
    char go[600], done[600];
    snprintf(go, sizeof(go), "%s.go", getenv("EFS_FAULT_K201"));
    snprintf(done, sizeof(done), "%s.released", getenv("EFS_FAULT_K201"));
    while (access(go, F_OK))
        usleep(10000);
    dcache_snapshot_done(ino, k201_ci);
    fprintf(stderr, "k201-released ino=%llu ci=%u\n", (unsigned long long)ino, k201_ci);
    FILE *f = fopen(done, "w");
    if (f)
        fclose(f);
    return NULL;
}

/* 1: leave this held entry out of the drop */
static int k201_force(const struct report_held *held, uint32_t nheld)
{
    static int done;
    const char *path = getenv("EFS_FAULT_K201");
    FILE *f;
    uint32_t dead = 0;
    for (uint32_t i = 0; i < nheld; i++)
        dead |= held[i].gone == 2;
    if (done || !dead || !path || !(f = fopen(path, "r")))
        return 0;
    int got = fscanf(f, "%15s %u", k201_mode, &k201_ci);
    fclose(f);
    if (got != 2)
        return 0;
    done = 1;
    efs_ino_t ino = held[0].ino;
    uint32_t s = dcache_slot(ino, k201_ci), snaps = 0;
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, k201_ci);
    int had = e != NULL;
    if (e && !strncmp(k201_mode, "pin", 3))
        snaps = ++e->snapshots;
    pthread_mutex_unlock(dcache_mu(s));
    if (!strcmp(k201_mode, "gone"))
        dcache_drop_locked(ino, k201_ci, 0);
    if (snaps) {
        pthread_t t;
        if (!pthread_create(&t, NULL, k201_release, (void *)(uintptr_t)ino))
            pthread_detach(t);
    }
    fprintf(stderr, "k201-forced mode=%s ino=%llu ci=%u had=%d snapshots=%u\n", k201_mode, (unsigned long long)ino,
            k201_ci, had, snaps);
    return 0;
}

static uint32_t report_units_remark(const struct report_held *held, uint32_t nheld)
{
    (void)k201_force(held, nheld);
''')
sub(w, "        if (!held[i].gone || !report_drop_chunk(", '''        if (!strcmp(k201_mode, "omit") && held[i].gone && held[i].ci == k201_ci)
            fprintf(stderr, "k201-omitted ci=%u\\n", held[i].ci);
        else if (!held[i].gone || !report_drop_chunk(''')

t = 'tests/test_k201_mounted.py'
if sys.argv[1:] == ['assert']:  # the forced state under the test's own checks: the otrunc round only, no cell report
    sub(t, "    for how in ('ftruncate', 'otrunc', 'unlink', 'rename', 'below') if 'dropped' in CASES else ():\n",
           "    for how in ('otrunc',) if 'dropped' in CASES else ():\n")
    sub(t, "        w = fault_writer(f'w-{how}', EFS_FAULT_GIVE_UP=str(give))\n",
           """        arm = work / 'k201.arm'
        arm.write_text(os.environ['K201_CELL'] + '\\n')
        w = fault_writer(f'w-{how}', EFS_FAULT_GIVE_UP=str(give), EFS_FAULT_K201=str(arm))
""")
    sub(t, "        ran = result(os.close if how == 'otrunc' else os.fsync, first)\n",
           """        ran = result(os.close if how == 'otrunc' else os.fsync, first)
        if arm.read_text().startswith('pin'):
            Path(f'{arm}.go').touch()
            time.sleep(0.5)
""")
    # A pinned chunk makes the next fsync() EIO, with or without the change under test: let the count assertion judge.
    sub(t, "        assert got == want and not give.exists(), (how, 'after the give-up', got)\n",
           "        assert (got == want or arm.read_text().startswith('pin')) and not give.exists(), (how, 'after the give-up', got)\n")
    raise SystemExit(0)
sub(t, "    for how in ('ftruncate', 'otrunc', 'unlink', 'rename', 'below') if 'dropped' in CASES else ():\n",
       "    for how in ('otrunc',) if 'dropped' in CASES else ():\n")
sub(t, "        w = fault_writer(f'w-{how}', EFS_FAULT_GIVE_UP=str(give))\n",
       """        mode, k = os.environ['K201_CELL'].split()
        arm = work / 'k201.arm'
        arm.write_text(f'{mode} {k}\\n')
        w = fault_writer(f'w-{how}', EFS_FAULT_GIVE_UP=str(give), EFS_FAULT_K201=str(arm))
""")
sub(t, "        first = os.dup(fd) if how == 'otrunc' else fd\n", """        first = os.dup(fd) if how == 'otrunc' else fd
        def release():
            Path(f'{arm}.go').touch()
            deadline = time.monotonic() + 10
            while not Path(f'{arm}.released').exists():
                assert time.monotonic() < deadline, 'pin not released'
                time.sleep(0.01)
        ran = result(os.close, first)
        if mode == 'pin-before':
            release()
        calls = [result(os.fsync, fd), result(os.fsync, asks), result(os.pwrite, fd, TAIL, 0)]
        if mode == 'pin-after':
            release()
        calls += [result(os.fsync, fd), result(os.fsync, quiet)]
        late = os.open(path, os.O_WRONLY)
        calls += [result(os.fsync, late), result(os.close, late)]
        want = old[:head * BLK]
        if calls[2] == 'OK':
            want = TAIL + want[len(TAIL):]
        bad = []
        def chunks(where, got):
            size, data = got
            row = []
            for i in range(end):
                b = data[i * BLK:(i + 1) * BLK]
                e = want[i * BLK:(i + 1) * BLK]
                row.append('-' if not b and not e else 'ok' if b == e else 'NEW' if b == new[i * BLK:i * BLK + len(b)]
                           else 'short' if len(b) < len(e) else 'OTHER')
            print(f'K201-AT {where} size={size} ' + ' '.join(row), flush=True)
            if (size, data) != (len(want), want):
                bad.append(where)
        chunks('writer', (os.fstat(asks).st_size, os.pread(asks, SIZE, 0)))
        chunks('other', see(other, how))
        closes = [result(os.close, x) for x in (fd, asks, quiet)]
        w.close()
        k33_daemons.fence_exited_mount(c, w)
        fresh = Mount(c, 1, 'fresh-cell', env=env)
        chunks('remount', see(fresh, how))
        chunks('other-after', see(other, how))
        for line in w.text().splitlines():
            if any(s in line for s in ('report-drop', 'k201-forced', 'k201-released', 'k201-omitted', 'fault-give-up',
                                       'k201-chunk', 'k201-held')) and f'{ino}' in line or 'k201-omitted' in line:
                print('K201-TRACE', line[:220])
        total = [sum(map(int, x)) for x in zip(*re.findall(
            rf'report-drop ino={ino} lost=-?\\d+ chunks=(\\d+) bytes=(\\d+) kept=(\\d+)', w.text()))]
        print(f'K201-CELL {mode} ci={k} close={ran} calls={calls} closes={closes} dropped={total} bad={bad}', flush=True)
        raise SystemExit(3 if bad else 0)
""")
