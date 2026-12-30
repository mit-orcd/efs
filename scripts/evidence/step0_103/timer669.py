#!/usr/bin/env python3
"""Counting build for K669: time each CREATE_RETAINED round trip in the client (K669T lines)."""
import sys
p = sys.argv[1] + '/src/client/inode_rpc.c'
s = open(p).read()
a = '''    int rc=rpc_send_recv_owner(request.create.parent,EFS_MSG_CREATE_RETAINED,
        &request,sizeof(request),EFS_MSG_CREATE_RETAINED_REPLY,&reply,sizeof(reply));
'''
assert s.count(a) == 1
s = s.replace(a, '''    struct timespec k_a,k_b;clock_gettime(CLOCK_MONOTONIC,&k_a);
''' + a + '''    clock_gettime(CLOCK_MONOTONIC,&k_b);
    fprintf(stderr,"K669T probe=%d us=%.1f\\n",probe,(k_b.tv_sec-k_a.tv_sec)*1e6+(k_b.tv_nsec-k_a.tv_nsec)/1e3);
''')
open(p, 'w').write('#include <time.h>\n' + s)
print('patched', p)
