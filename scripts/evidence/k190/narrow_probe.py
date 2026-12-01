#!/usr/bin/env python3
"""K190 piece A: two source edits for a scratch tree, never for a commit.

narrow_probe.py keep TREE         stream_rate.py keeps the member logs, the mount log and every fsync() time of a run
                                  with an fsync() over 0.5 s, in the directory K190_KEEP names.
narrow_probe.py count TREE FILE   host_pub_narrow appends "ino chunk claim size" to FILE for each claim it lowers
                                  (rebuild efsd and tests/faults/efsd after it).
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
    rep(Path(sys.argv[2]) / 'src/server/raft_host.c', """                host_pub_cut_units(x, 1, size);
    }
}""", """            {
                FILE *pf = fopen("%s", "a");
                if (pf) {
                    if (rd64be(x->cmd[0] + 13) > size)
                        fprintf(pf, "%%llu %%u %%llu %%llu\\n", (unsigned long long)x->ino, x->ci0,
                                (unsigned long long)rd64be(x->cmd[0] + 13), (unsigned long long)size);
                    fclose(pf);
                }
                host_pub_cut_units(x, 1, size);
            }
    }
}""" % sys.argv[3])
