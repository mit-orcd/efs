#!/usr/bin/env python3
"""patch_devel.py TREE: K186 client hooks for devel 168d066d0, for a host copy of the source only (never into src/).

patch.py is the Nov 28 version and does not apply to this source. efs-fuse then reads (unset: unchanged behaviour):
  EFS_K186_CTL=FILE    one "K186 req" line per read request (time, pid, offset, size); while FILE holds "hold N",
                       a request at offset >= N waits
  EFS_K186_MAXREAD=N   mount with max_read=N instead of 1048576
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])


def patch(rel, old, new):
    p = tree / rel
    s = p.read_text()
    assert s.count(old) == 1, (rel, old, s.count(old))
    p.write_text(s.replace(old, new))


HOOK = r'''static void k186_hook(fuse_req_t req, size_t size, off_t off)
{
    const char *ctl = getenv("EFS_K186_CTL");
    struct timespec ts;
    long long from;
    if (!ctl)
        return;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    fprintf(stderr, "K186 req t=%lld.%06ld pid=%d off=%lld size=%zu\n", (long long)ts.tv_sec, ts.tv_nsec / 1000,
            (int)fuse_req_ctx(req)->pid, (long long)off, size);
    for (;;) {
        FILE *f = fopen(ctl, "r");
        int held = f && fscanf(f, "hold %lld", &from) == 1 && (long long)off >= from;
        if (f)
            fclose(f);
        if (!held)
            return;
        usleep(10000);
    }
}

#define LL_READ_REFS_MAX 32
'''
patch('src/client/efs_fuse/ll_run.c', '#define LL_READ_REFS_MAX 32\n', HOOK)
patch('src/client/efs_fuse/ll_run.c', '    int n, owned = 0;\n    t_req = req;\n    /* Zero-copy reply',
      '    int n, owned = 0;\n    k186_hook(req, size, off);\n    t_req = req;\n    /* Zero-copy reply')
patch('src/client/efs_fuse/main.c', '        if(i==0 && fuse_opt_add_arg(&configured,\n'
      '            "-omax_read=1048576,max_threads=128,max_idle_threads=8")!=0)goto failed;\n',
      '        char k186[96];\n'
      '        snprintf(k186,sizeof(k186),"-omax_read=%s,max_threads=128,max_idle_threads=8",\n'
      '            getenv("EFS_K186_MAXREAD")?getenv("EFS_K186_MAXREAD"):"1048576");\n'
      '        if(i==0 && fuse_opt_add_arg(&configured,k186)!=0)goto failed;\n')
patch('src/client/efs_fuse/plock_init.c', '        conn->max_read = 1u << 20;\n',
      '        conn->max_read = getenv("EFS_K186_MAXREAD") ? (unsigned)atoi(getenv("EFS_K186_MAXREAD")) : 1u << 20;\n')
print('K186 hooks applied')
