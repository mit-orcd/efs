"""Apply to a disposable git archive of d64164fe8b78 only. No installed or reused store."""
from pathlib import Path
import sys, re
k=int(sys.argv[1])
assert k in (128,256,512,1024,2048,4096)
assert not Path('.git').exists() and not Path('efsd').exists()
def change(name,a,b,n=1):
 p=Path(name)
 s=p.read_text()
 assert s.count(a)==n,(p,a)
 p.write_text(s.replace(a,b))
change('include/efs/common.h','#define EFS_DEFAULT_CHUNK_SIZE (128 * 1024)',f'#define EFS_DEFAULT_CHUNK_SIZE ({k} * 1024)')
# Preserve a 32 MiB slab. A 64-worker drain reserves one parity and one copy
# per worker, charged one whole chunk each. Set the same drain budget on all arms.
change('src/client/bufpool.c','#define BUF_SLAB_N 256','#define BUF_SLAB_N ((32 * 1024 * 1024) / EFS_CHUNK_SIZE)')
change('src/client/bufpool.c','_Static_assert(EFS_CHUNK_SIZE == 128 * 1024, "BUF_PARITY_RESERVE assumes 128 KiB chunks: re-derive it");',
'''_Static_assert(2 * BUF_PARITY_RESERVE <= (512ull << 20), "trial needs drain headroom for parity and copies");
_Static_assert(EFS_FRAGMENT_SIZE * 2 == EFS_CHUNK_SIZE && SLAB_BYTES == (32ull<<20), "trial geometry");''')
# Allocate the temporary range bitmap only if the entry has one. Each copy
# belongs to its lexical scope (including continue, break and error returns).
f='src/client/write.c'
change(f,'_Static_assert(8 * DCACHE_OWN_WORDS <= 16 * 1024, "a larger chunk needs the record copies off the thread stacks");',
'''static void trial_free_bitmap(uint64_t **ptr) { free(*ptr); }''')
for number,lock in enumerate(('mu','mu','dcache_mu(s)')):
 space='        ' if number==1 else '    '
 def ind(s):return s.replace('\n','\n'+space)
 p=Path(f)
 src=p.read_text()
 old=ind('''uint64_t own_copy[DCACHE_OWN_WORDS];
const uint64_t *own = NULL;
if (e->own) {
    memcpy(own_copy, e->own, sizeof(own_copy));
    own = own_copy;
}''')
 new=ind('''uint64_t *own_copy __attribute__((cleanup(trial_free_bitmap))) = NULL;
const uint64_t *own = NULL;
if (e->own) {
    own_copy = malloc(DCACHE_OWN_WORDS * sizeof(*own_copy));
    if (!own_copy) {
        pthread_mutex_unlock(LOCK);
        pthread_mutex_unlock(io);
        return EFS_ERR_NOMEM;
    }
    memcpy(own_copy, e->own, DCACHE_OWN_WORDS * sizeof(*own_copy));
    own = own_copy;
}'''.replace('LOCK',lock))
 assert old in src
 p.write_text(src.replace(old,new,1))
assert 'own_copy[' not in Path(f).read_text()
# Only timing code in the server. Time spent after grabbing the mutex is
# measured inside the critical section, report totals after releasing it.
change('src/server/put_fence.c','static int storage_fence_begin(','''#include <time.h>
__thread uint64_t trial_locked_ns;
static int storage_fence_begin(''')
change('src/server/put_fence.c','pthread_mutex_lock(mu);uint32_t floor=0;rc=storage_fence_read(path,uuid,&floor);',
'''pthread_mutex_lock(mu);
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    trial_locked_ns = now.tv_sec * 1000000000ull + now.tv_nsec;
    uint32_t floor=0;rc=storage_fence_read(path,uuid,&floor);''',1)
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
change(f,'    rc=server_put_stream_begin(s,ticket.id.client_uuid','''    uint64_t tq=trial_now(), store_ns=0;
    rc=server_put_stream_begin(s,ticket.id.client_uuid''')
change(f,'    if(rc!=EFS_OK)return rc;\n    pthread_mutex_lock(&s->lock);','''    if(rc!=EFS_OK)return rc;
    uint64_t acquired=trial_locked_ns, ready=trial_now();
    pthread_mutex_lock(&s->lock);''')
change(f,'        rc=efs_store_put(&store,&fid,data,ticket.fragment_len,ticket.checksums[fi]);','''        uint64_t ts=trial_now();
        rc=efs_store_put(&store,&fid,data,ticket.fragment_len,ticket.checksums[fi]);
        store_ns=trial_now()-ts;''')
change(f,'    server_put_session_end(&guard);','''    uint64_t done=trial_now();
    server_put_session_end(&guard);
    trial_note(tb-ta,acquired-tq,ready-acquired,done-acquired,store_ns,ticket.fragment_len,rc);''')
