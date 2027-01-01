"""Measure elapsed time only in a private unpacked build of the guard change."""
from pathlib import Path
def change(file,a,b):
    p=Path(file)
    s=p.read_text()
    assert not Path('.git').exists() and s.count(a)==1, (file,a)
    p.write_text(s.replace(a,b))
# Only timing code in the server. Time spent after grabbing the mutex is
# measured inside the critical section, report totals after releasing it.
change('src/server/put_fence.c','static int storage_fence_begin(','''#include <time.h>
__thread uint64_t trial_locked_ns;
static int storage_fence_begin(''')
change('src/server/put_fence.c','if(pthread_rwlock_rdlock(mu))return EFS_ERR_IO;\n    uint32_t floor=0;rc=',
'''if(pthread_rwlock_rdlock(mu))return EFS_ERR_IO;
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    trial_locked_ns = now.tv_sec * 1000000000ull + now.tv_nsec;
    uint32_t floor=0;rc=''')
f='src/server/put_upload.c'
change(f,'#include "efs/telemetry.h"',r'''#include "efs/telemetry.h"
#include <time.h>
extern __thread uint64_t trial_locked_ns;
static uint64_t trial_now(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return now.tv_sec * 1000000000ull + now.tv_nsec;
}
static uint64_t trials[8];
static void trial_note(uint64_t authority, uint64_t queue, uint64_t floor, uint64_t held,
                       uint64_t store, uint64_t bytes, int rc) {
    uint64_t parts[] = {authority,queue,floor,held,store,bytes,rc!=EFS_OK,1};
    for (unsigned i=0; i<8; i++)
        __atomic_fetch_add(trials+i,parts[i],__ATOMIC_RELAXED);
}
__attribute__((destructor)) static void trial_summary(void) {
    fprintf(stderr,"PUT_NS status queue floors held store bytes errors count");
    for (unsigned i=0; i<8; i++)
        fprintf(stderr," %llu",(unsigned long long)__atomic_load_n(trials+i,__ATOMIC_RELAXED));
    fprintf(stderr,"\n");
}''')
change(f,'\n    server_raft_host_submit(query,sizeof(query),&authority);',
'''
    uint64_t ta=trial_now();
    server_raft_host_submit(query,sizeof(query),&authority);
    uint64_t tb=trial_now();''')
change(f,'    rc=server_put_fragment_begin(s,&ticket,fi,&guard);','''    uint64_t tq=trial_now(), store_ns=0;
    rc=server_put_fragment_begin(s,&ticket,fi,&guard);''')
change(f,'    if(rc!=EFS_OK)return rc;\n    pthread_mutex_lock(&s->lock);','''    if(rc!=EFS_OK)return rc;
    uint64_t acquired=trial_locked_ns, ready=trial_now();
    pthread_mutex_lock(&s->lock);''')
change(f,'        rc=efs_store_put(&store,&fid,data,ticket.fragment_len,ticket.checksums[fi]);','''        uint64_t ts=trial_now();
        rc=efs_store_put(&store,&fid,data,ticket.fragment_len,ticket.checksums[fi]);
        store_ns=trial_now()-ts;''')
change(f,'    server_put_session_end(&guard);','''    uint64_t done=trial_now();
    server_put_session_end(&guard);
    trial_note(tb-ta,acquired-tq,ready-acquired,done-acquired,store_ns,ticket.fragment_len,rc);''')
