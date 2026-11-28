/* Run inside a separately owned cgroup-v2 service with MemoryMax=250M:
 * test_bufpool_cgroup 131072000. No host cgroup configuration is changed here.
 * The pre-fix default reports384MiB and fails before allocating any payload. */
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <stdint.h>
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
uint64_t efs_net_deadline_ms(void);
uint64_t efs_net_deadline_ms(void){return 0;} /* progress.c */
#include "../src/client/bufpool.c"
int main(int argc,char **argv)
{
    assert(argc==2 || (argc==3 && !strcmp(argv[2],"keep-env")));
    if(argc==2) { unsetenv("EFS_DCACHE_HARD_BYTES");unsetenv("EFS_DCACHE_DRAIN_BYTES");unsetenv("EFS_DCACHE_READ_BYTES"); }
    uint64_t live,reserved,backing,limit,expected=strtoull(argv[1],NULL,10);
    efs_buf_budget_stats(&live,&reserved,&backing,&limit);
    printf("body_limit=%llu expected_max=%llu\n",(unsigned long long)limit,(unsigned long long)expected);fflush(stdout);
    assert(limit<=expected && limit>=3*EFS_CHUNK_SIZE);
    void *first=efs_buf_alloc(EFS_CHUNK_SIZE);assert(first);
    efs_buf_budget_stats(&live,&reserved,&backing,&limit);
    assert(backing<=g_hard+g_drain); /* a small write must not spend read headroom */
    efs_buf_free(first,EFS_CHUNK_SIZE);
    void *bodies[4096];size_t n=0;
    while(n<4096 && (bodies[n]=efs_buf_alloc_read(EFS_CHUNK_SIZE))) {
        memset(bodies[n],0xa5,EFS_CHUNK_SIZE);n++;
    }
    assert(n>0 && n<4096);
    efs_buf_budget_stats(&live,&reserved,&backing,&limit);
    assert(live==(uint64_t)n*EFS_CHUNK_SIZE && backing<=limit && live<=limit);
    for(size_t i=0;i<n;i++)efs_buf_free(bodies[i],EFS_CHUNK_SIZE);
    efs_buf_budget_stats(&live,&reserved,&backing,&limit);assert(!live && !reserved && backing<=limit);
    assert(!efs_buf_reserve(EFS_CHUNK_SIZE));void *p=efs_buf_alloc(EFS_CHUNK_SIZE);assert(p);
    efs_buf_unreserve();efs_buf_free(p,EFS_CHUNK_SIZE);
    puts("PASS: capped backing, demand headroom, release and subsequent write reservation");return 0;
}
