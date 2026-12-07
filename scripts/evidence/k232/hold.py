#!/usr/bin/env python3
"""K232 part 2, scratch trees only: hold.py TREE adds a test hook to src/server/raft_host.c: while the file named by
EFS_FAULT_GROUP_ELECT_HOLD_FILE exists and holds a Raft group number (0 or 2), this member does not tick that group's
replica, so it neither campaigns nor times out a leader: the group stays leaderless on every member that sets the
hook. Build the tree with `make EFS_FAULTS=1 efsd efs-fuse efs-mgmt`. Apply the same file to the compared trees."""
import sys
from pathlib import Path

path = Path(sys.argv[1], 'src/server/raft_host.c')
text = path.read_text()
old = '                        (void)efs_raft_tick(h->g[i].r);\n'
assert text.count(old) == 1
text = text.replace(old, '''                        if (!host_elect_held(h->g[i].group))
                            (void)efs_raft_tick(h->g[i].r);
''')
anchor = 'static int host_apply(void *app, uint64_t index, uint64_t term,'
assert text.count(anchor) == 1
text = text.replace(anchor, '''static int host_elect_held(uint8_t group)
{
    const char *p = getenv("EFS_FAULT_GROUP_ELECT_HOLD_FILE");
    FILE *f = p ? fopen(p, "r") : NULL;
    int held = -1;

    if (f) {
        if (fscanf(f, "%d", &held) != 1)
            held = -1;
        fclose(f);
    }
    return held == (int)group;
}

''' + anchor)
path.write_text(text)
