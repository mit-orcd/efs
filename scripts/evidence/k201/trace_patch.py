# scratch only: one line per chunk report_drop_chunk() looks at, and the K201 count assert made a note so the content checks run
def sub(p, a, b):
    s = open(p).read()
    assert s.count(a) == 1, (p, a, s.count(a))
    open(p, 'w').write(s.replace(a, b))
w = 'src/client/write.c'
T = 'fprintf(stderr, "k201-chunk ino=%llu ci=%u dead=%d lost=%lld '
sub(w, "    if (past && held)\n        return 0;\n", '''    ''' + T + '''past=%d had=%d held=%d settled=%d busy=%d\\n", (unsigned long long)ino, ci, dead,
            (long long)lost, past, had, held, settled, busy);
    if (past && held)
        return 0;
''')
sub(w, "    *kept += still;\n    return 1;\n", '''    *kept += still;
    ''' + T + '''counted=%d still=%d\\n", (unsigned long long)ino, ci, dead, (long long)lost, had && !still, still);
    return 1;
''')
sub(w, "        past |= held[i].gone;\n", '''        past |= held[i].gone;
        fprintf(stderr, "k201-held ino=%llu ci=%u gone=%d\\n", (unsigned long long)ino, held[i].ci, held[i].gone);
''')
sub(w, """                                int sync, const struct efs_report_pubid *pubid)
{
#if EFS_FAULTS
    uint32_t withheld = 0;""", """                                int sync, const struct efs_report_pubid *pubid)
{
    static uint32_t k201_report;
    uint32_t k201_r = __atomic_add_fetch(&k201_report, 1, __ATOMIC_RELAXED);
    for (uint32_t i = 0; i < n; ++i)
        fprintf(stderr, "k201-report r=%u ino=%llu ci=%u sync=%d\\n", k201_r, (unsigned long long)records[i].ino,
                records[i].chunk_index, sync);
#if EFS_FAULTS
    uint32_t withheld = 0;""")
# on a count mismatch: every chunk on the writer's mount, the other mount and a fresh one, then stop the run
sub('tests/test_k201_mounted.py', "        assert total == (end - 1, (end - 1) * BLK, 0), (how, 'the whole write() discarded, none cached', drops)\n",
    """        if total != (end - 1, (end - 1) * BLK, 0):
            print('K201-COUNT', how, drops, flush=True)
            want = TAIL + old[:head * BLK][len(TAIL):]
            def chunks(where, got):
                for i in range(end):
                    b = got[i * BLK:(i + 1) * BLK]
                    state = ('absent' if not b else 'expected' if b == want[i * BLK:(i + 1) * BLK]
                             else 'NEW' if b == new[i * BLK:(i + 1) * BLK] else 'old' if b == old[i * BLK:(i + 1) * BLK] else 'OTHER')
                    print(f'K201-CHUNK {where} ci={i} {state} len={len(b)}', flush=True)
            chunks('writer', os.pread(asks, SIZE, 0))
            chunks('other', see(other, how)[1])
            fresh = Mount(c, 1, f'fresh-{how}', env=env)
            chunks('remount', see(fresh, how)[1])
            raise SystemExit(3)
""")
