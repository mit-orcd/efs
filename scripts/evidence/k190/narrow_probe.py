#!/usr/bin/env python3
"""K190 piece A: two source edits for a scratch tree, never for a commit.

narrow_probe.py keep TREE         stream_rate.py keeps the member logs, the mount log and every fsync() time of a run
                                  with an fsync() over 0.5 s, in the directory K190_KEEP names.
narrow_probe.py count TREE FILE   host_pub_narrow appends "ino chunk claim size" to FILE for each claim it lowers,
                                  and its caller appends "records lanes nanoseconds" to FILE.calls for each call:
                                  the units it was given, the distinct lanes of their records and the time the call
                                  took (rebuild efsd and tests/faults/efsd after it).
"""
import sys
from pathlib import Path


def rep(path, old, new):
    s = path.read_text()
    assert s.count(old) == 1, (path, old)
    path.write_text(s.replace(old, new))


if sys.argv[1] == 'keep':
    line = "        print('RESULT ' + json.dumps(out), flush=True)\n"
    rep(Path(sys.argv[2]) / 'scripts/evidence/k190/stream_rate.py', line, """        keep = os.environ.get('K190_KEEP')
        if keep and max(syncs) > 0.5:
            os.makedirs(keep, exist_ok=True)
            for i in (1, 2, 3):
                Path(keep, f'member{i}.log').write_text(c.log(i))
            Path(keep, 'mount.log').write_text(text)
            Path(keep, 'syncs.txt').write_text(' '.join(f'{x:.3f}' for x in syncs))
""" + line)
else:
    assert sys.argv[1] == 'count'
    source = Path(sys.argv[2]) / 'src/server/raft_host.c'
    rep(source, """                host_pub_cut_units(u, 1, size);
""", """            {
                FILE *pf = fopen("%s", "a");
                if (pf) {
                    if (rd64be(u->cmd[0] + 13) > size)
                        fprintf(pf, "%%llu %%u %%llu %%llu\\n", (unsigned long long)u->ino, rd32be(u->cmd[0] + 9),
                                (unsigned long long)rd64be(u->cmd[0] + 13), (unsigned long long)size);
                    fclose(pf);
                }
                host_pub_cut_units(u, 1, size);
            }
""" % sys.argv[3])
    rep(source, """            cut.rc = host_pub_narrow(h, units, cs);
""", """        {
            struct timespec pa, pb;
            uint32_t pn = 0;
            uint64_t pm = 0;
            for (struct host_pub_unit *x = units; x; x = x->next, pn++)
                for (uint32_t i = 0; i < x->n; i++)
                    pm |= 1ull << (rd32be(x->cmd[i] + 9) %% EFS_META_LANES);
            clock_gettime(CLOCK_MONOTONIC, &pa);
            cut.rc = host_pub_narrow(h, units, cs);
            clock_gettime(CLOCK_MONOTONIC, &pb);
            FILE *pf = fopen("%s.calls", "a");
            if (pf) {
                fprintf(pf, "%%u %%d %%lld\\n", pn, __builtin_popcountll(pm),
                        (long long)(pb.tv_sec - pa.tv_sec) * 1000000000 + (pb.tv_nsec - pa.tv_nsec));
                fclose(pf);
            }
        }
""" % sys.argv[3])
