#!/usr/bin/env python3
"""patch.py TREE: K186 client hooks, for a host copy of the source only (never committed into src/).

efs-fuse then reads these variables (all unset: unchanged behaviour):
  EFS_K186_CTL=FILE    print one "K186 req" line per read request; if FILE holds "fail N", "short N" or "hold N", a
                       request at offset >= N is answered EIO, answered with only its first 100 bytes, or kept waiting
                       until FILE no longer says hold (a test gate, to place another mount's step inside one read())
  EFS_K186_MAXREAD=N   mount with max_read=N instead of 524288
  EFS_K186_TTL_S=N     a pulled chunk mapping stays fresh for N seconds instead of 200 ms
  EFS_K186_NOCACHE=1   nothing put in the read cache is ever served again
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])


def patch(rel, edits):
    p = tree / rel
    s = p.read_text()
    for old, new in edits:
        assert s.count(old) == 1, (rel, old, s.count(old))
        s = s.replace(old, new)
    p.write_text(s)


HOOK = r'''static int k186_hook(fuse_req_t req, size_t *size, off_t off, struct fuse_file_info *fi)
{
    const char *ctl = getenv("EFS_K186_CTL");
    char what[8] = "";
    long long from = 0;
    if (!ctl)
        return 0;
    fprintf(stderr, "K186 req pid=%d fh=%llx off=%lld size=%zu flags=%x lock_owner=%llx\n",
            (int)fuse_req_ctx(req)->pid, (unsigned long long)fi->fh, (long long)off, *size, (unsigned)fi->flags,
            (unsigned long long)fi->lock_owner);
    for (;;) {
        FILE *f = fopen(ctl, "r");
        what[0] = 0;
        if (f) {
            if (fscanf(f, "%7s %lld", what, &from) != 2)
                what[0] = 0;
            fclose(f);
        }
        if (strcmp(what, "hold") || (long long)off < from)
            break;
        usleep(10000);
    }
    if (what[0] && (long long)off >= from) {
        if (!strcmp(what, "fail")) {
            fuse_reply_err(req, EIO);
            return 1;
        }
        if (!strcmp(what, "short") && *size > 100)
            *size = 100;
    }
    return 0;
}

#define LL_READ_REFS_MAX 32
'''
patch('src/client/efs_fuse/ll_run.c', [
    ('#define LL_READ_REFS_MAX 32\n', HOOK),
    ('    char *buf;\n    int n, owned = 0;\n    t_req = req;\n    /* Zero-copy reply',
     '    char *buf;\n    int n, owned = 0;\n    if (k186_hook(req, &size, off, fi))\n        return;\n    t_req = req;\n    /* Zero-copy reply'),
])
patch('src/client/efs_fuse/main.c', [
    ('        if(i==0 && fuse_opt_add_arg(&configured,\n            "-omax_read=524288,max_threads=32,max_idle_threads=8")!=0)goto failed;\n',
     '        char k186[96];\n'
     '        snprintf(k186,sizeof(k186),"-omax_read=%s,max_threads=32,max_idle_threads=8",\n'
     '            getenv("EFS_K186_MAXREAD")?getenv("EFS_K186_MAXREAD"):"524288");\n'
     '        if(i==0 && fuse_opt_add_arg(&configured,k186)!=0)goto failed;\n'),
])
patch('src/client/efs_fuse/plock_init.c', [
    ('        conn->max_read = 512u << 10;\n',
     '        conn->max_read = getenv("EFS_K186_MAXREAD") ? (unsigned)atoi(getenv("EFS_K186_MAXREAD")) : 512u << 10;\n'),
])
patch('src/client/ops.c', [
    ('static const uint64_t map_fresh_ttl = 200000; /* microseconds */\n',
     'static uint64_t map_fresh_ttl = 200000; /* microseconds */\n'),
    ('static void map_fresh_init(void)\n{\n',
     'static void map_fresh_init(void)\n{\n'
     '    if (getenv("EFS_K186_TTL_S"))\n        map_fresh_ttl = 1000000ull * (uint64_t)atoi(getenv("EFS_K186_TTL_S"));\n'),
])
patch('src/client/read.c', [
    ('    e->gen = tg;\n', '    e->gen = getenv("EFS_K186_NOCACHE") ? 0 : tg;\n'),
])
print('K186 hooks applied')
