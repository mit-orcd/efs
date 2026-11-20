#!/usr/bin/env python3
"""Control for K136: add only the held-CREATE FIFO hook to an unfixed tree. Usage: control_hold_patch.py <tree>"""
import sys
import re
p=sys.argv[1]+"/src/server/raft_host.c"
s=open(p).read()
a="""        if (rc == EFS_OK && fence)
            cmd[1] |= HOST_CREATE_F_FENCE;
        if (rc == EFS_OK)
            rc = host_propose(h, dg, cmd, clen, &idx, &term, &hint);"""
assert s.count(a)==1
b="""        if (rc == EFS_OK && fence)
            cmd[1] |= HOST_CREATE_F_FENCE;
#if EFS_FAULTS
        if(rc==EFS_OK && pg!=dg)
            host_fault_hold_file("EFS_FAULT_CREATE_HOLD_PROPOSE_FILE");
#endif
        if (rc == EFS_OK)
            rc = host_propose(h, dg, cmd, clen, &idx, &term, &hint);"""
s=s.replace(a,b)
a2="static void host_create_ex(efs_ino_t parent, const char *name, uint32_t mode,"
assert s.count(a2)==1
s=s.replace(a2,"#if EFS_FAULTS\nstatic void host_fault_hold_file(const char *env);\n#endif\n"+a2)
open(p,"w").write(s)
