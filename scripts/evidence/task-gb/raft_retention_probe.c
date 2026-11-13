/* Investigation driver, not a cluster or host snapshot test. Production
 * store and production window; synthetic 1 MiB commands, no fault hooks.
 * Caller supplies a NEW empty directory. Runner retains binary and logs. */
#include "efs/raft_disk.h"
#include "raft_disk_internal.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define BODY (1u << 20)
static double started;
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return t.tv_sec+t.tv_nsec/1e9; }
static void sample(struct efs_raft_disk *d,const char *phase) {
    pthread_mutex_lock(&d->mu);
    struct stat st; assert(!fstat(d->fd,&st));
    struct raft_disk_group *g=d->g[0];
    printf("phase=%s elapsed=%.6f valid_bytes=%llu file_bytes=%llu allocated_bytes=%llu entries=%u floor=%llu snap=%llu command_bytes=%llu old_command_bytes=%llu new_command_bytes=%llu live_record_bytes=%llu rotations=%llu check_at=%llu\n",
        phase,now()-started,(unsigned long long)d->bytes,
        (unsigned long long)st.st_size,(unsigned long long)st.st_blocks*512,g->n,
        (unsigned long long)g->log_base+1,(unsigned long long)g->snap_idx,
        (unsigned long long)g->bytes_all,(unsigned long long)g->bytes_old,
        (unsigned long long)(g->bytes_all-g->bytes_old),
        (unsigned long long)raft_group_live_bytes(g),
        (unsigned long long)d->rotations,(unsigned long long)d->check_at);
    pthread_mutex_unlock(&d->mu);
}
int main(int argc,char **argv) {
    assert(argc==2); struct stat st; assert(stat(argv[1],&st)!=0);
    setvbuf(stdout,NULL,_IONBF,0); started=now();
    /* NOSYNC is an explicitly scoped store experiment. It avoids per-entry
     * fsync, background concurrency and any change to production settings.
     * A separate SYNC variant is selected by the runner's argument. */
    int sync=getenv("PROBE_SYNC")!=NULL;
    struct efs_raft_disk *d=efs_raft_disk_open(argv[1],sync?EFS_RAFT_DISK_SYNC:EFS_RAFT_DISK_NOSYNC); assert(d);
    struct efs_raft_store *s=efs_raft_disk_group(d,0); assert(s);
    unsigned char *body=malloc(BODY); assert(body); memset(body,0x5a,BODY);
    printf("window=%llu command_size=%u sync=%d faults=%d\n",(unsigned long long)EFS_RAFT_SNAP_BYTES,BODY,sync,EFS_FAULTS);
    sample(d,"empty");
    for(unsigned i=1;i<=2048;i++) {
        memcpy(body,&i,sizeof(i)); assert(s->append(s,i,1,body,BODY)==EFS_OK);
        if(i%64==0 || i==211) sample(d,"append");
        if(i==211) {
            uint64_t before=efs_raft_disk_bytes(d); sleep(2); sample(d,"idle-below-threshold");
            assert(efs_raft_disk_bytes(d)==before);
            if(getenv("PROBE_EARLY")) {
                assert(s->save_snap(s,i,1)==EFS_OK); sample(d,"forced-early-snapshot");
                assert(d->g[0]->n==211 && s->log_floor(s)==1);
                assert(efs_raft_disk_rotate(d)==EFS_OK); sample(d,"forced-early-rotate");
                assert(d->g[0]->n==211 && s->log_floor(s)==1);
            }
        }
        /* Mirror byte cadence only; all synthetic entries treated as applied.
         * save_snap bypasses host KV/export prerequisites intentionally. */
        if(s->log_new_bytes(s)>=EFS_RAFT_SNAP_BYTES) {
            assert(s->save_snap(s,i,1)==EFS_OK); sample(d,"cadence-snapshot");
            assert(d->g[0]->bytes_old<=EFS_RAFT_SNAP_BYTES);
        }
    }
    /* In SYNC mode allow the async rotation a bounded 10 s to finish. */
    for(int i=0;i<1000;i++) {
        pthread_mutex_lock(&d->mu); int busy=d->rotating||d->rot_want; pthread_mutex_unlock(&d->mu);
        if(!busy)break;
        usleep(10000);
    }
    sample(d,"end");
    uint64_t end=efs_raft_disk_bytes(d); sleep(2); sample(d,"idle-tail"); assert(efs_raft_disk_bytes(d)==end);
    uint64_t floor=s->log_floor(s),last,term; assert(s->last(s,&last,&term)==EFS_OK);
    assert(floor>1); free(body); efs_raft_disk_close(d);
    d=efs_raft_disk_open(argv[1],sync?EFS_RAFT_DISK_SYNC:EFS_RAFT_DISK_NOSYNC); assert(d);
    s=efs_raft_disk_group(d,0); uint64_t li,lt; assert(s->last(s,&li,&lt)==EFS_OK);
    assert(li==last && lt==term && s->log_floor(s)==floor); sample(d,"reopen");
    body=malloc(BODY); assert(body);
    for(uint64_t i=floor;i<=last;i+=(last-floor?last-floor:1)) {
        uint32_t n=BODY,stored; uint64_t t;
        assert(s->get(s,i,&t,body,&n)==EFS_OK && n==BODY && t==1);
        memcpy(&stored,body,sizeof(stored)); assert(stored==i);
        for(unsigned j=sizeof(stored);j<BODY;j++)assert(body[j]==0x5a);
    }
    free(body);
    efs_raft_disk_close(d); puts("PASS scoped disk-store retention, idle and replay checks"); return 0;
}
