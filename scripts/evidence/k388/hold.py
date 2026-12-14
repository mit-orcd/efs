#!/usr/bin/env python3
# K388 test fault, scratch tree only: mount with K388_HOLD=P holds the write request at offset K388_HOLD_OFF while P.go is absent.
p = 'src/client/efs_fuse/write.c'
t = open(p).read()
i = t.index('int efs_fuse_write_buf(')
a = '    fuse_interrupt_watch();\n'
j = t.index(a, i) + len(a)
t = t[:j] + '''    {
        const char *hold = getenv("K388_HOLD"), *at = getenv("K388_HOLD_OFF");
        if (hold)
            fprintf(stderr, "K388 request off=%lld\\n", (long long)offset);
        if (hold && at && offset == strtoll(at, NULL, 10)) {
            char p[512];
            snprintf(p, sizeof(p), "%s.held", hold);
            FILE *f = fopen(p, "w");
            if (f)
                fclose(f);
            snprintf(p, sizeof(p), "%s.go", hold);
            while (access(p, F_OK) != 0)
                usleep(1000);
        }
    }
''' + t[j:]
open(p, 'w').write(t)
