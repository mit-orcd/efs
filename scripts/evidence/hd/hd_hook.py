import sys
p=sys.argv[1]
s=open(p).read()
old="""        rc=EFS_ERR_IO;
    } else
#endif
    rc = host_apply_dispatch(h, index, term, g->group, cmd, clen);"""
new="""        rc=EFS_ERR_IO;
    } else if (host_fault_group_held(g->group)) {
        rc=EFS_ERR_IO; /* test-only: this member's apply of the group lags; the same index is retried */
    } else
#endif
    rc = host_apply_dispatch(h, index, term, g->group, cmd, clen);"""
assert s.count(old)==1
s=s.replace(old,new)
i=s.index("static int host_apply(void *app, uint64_t index, uint64_t term,")
helper='''#if EFS_FAULTS
static int host_fault_group_held(uint8_t group)
{
    const char *path = getenv("EFS_FAULT_GROUP_APPLY_FILE");
    FILE *f = path ? fopen(path, "r") : NULL;
    int held = -1;

    if (f) {
        if (fscanf(f, "%d", &held) != 1)
            held = -1;
        fclose(f);
    }
    return held == (int)group;
}
#endif

'''
s=s[:i]+helper+s[i:]
open(p,'w').write(s)
