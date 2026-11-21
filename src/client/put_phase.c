/* Fixed, single-writer rows. The external reader never asks a producer to
 * stop. Odd/changed row sequences are skipped after bounded read attempts.
 * All shared words are atomic; no producer lock, syscall, allocation or I/O
 * other than the monotonic clock. The mmap lives until process exit. */
#include "put_phase.h"
#if EFS_PUT_PHASE_DIAGNOSTICS
#include "efs/common.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include "put_phase_layout.h"
_Static_assert(EFS_PP_COUNT==PP_PHASES, "phase schema");
static struct pp_file *pp;
static _Thread_local int pp_slot=-1;
static _Thread_local unsigned pp_depth;
static uint64_t get(const uint64_t *p) { return __atomic_load_n(p,__ATOMIC_RELAXED); }
static void set(uint64_t *p,uint64_t n) { __atomic_store_n(p,n,__ATOMIC_RELAXED); }
static void flag(unsigned f) { __atomic_fetch_or(&pp->h[8],f,__ATOMIC_RELAXED); }
static void add(uint64_t *p,uint64_t n)
{
    uint64_t old=get(p);
    if (UINT64_MAX-old<n) { set(p,UINT64_MAX); flag(PP_OVERFLOW); }
    else set(p,old+n);
}
static uint64_t now(int *ok)
{
#ifdef EFS_PUT_PHASE_TEST
    extern uint64_t efs_put_phase_test_clock(int *ok);
    return efs_put_phase_test_clock(ok);
#else
    struct timespec t;
    *ok=clock_gettime(CLOCK_MONOTONIC,&t)==0;
    return *ok?(uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec:0;
#endif
}
int efs_put_phase_init(const char *path)
{
    if (!path || !*path) return 0;
    if (pp || path[0]!='/') { errno=EINVAL; return -1; }
    /* Publish only a fully initialized file. link() is exclusive at the
     * requested name, unlike rename(), and never replaces another capture. */
    char temporary[PATH_MAX];
    int n=snprintf(temporary,sizeof(temporary),"%s.init.%ld",path,(long)getpid());
    if (n<0 || (size_t)n>=sizeof(temporary)) { errno=ENAMETOOLONG; return -1; }
    int fd=open(temporary,O_RDWR|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if (fd<0) return -1;
    struct pp_file *map=MAP_FAILED;
    if (!ftruncate(fd,sizeof(*map)))
        map=mmap(NULL,sizeof(*map),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
    int saved=errno;
    if (map==MAP_FAILED) { close(fd); unlink(temporary); errno=saved; return -1; }
    /* Touch every page before workers; no lazy initialization on PUT. */
    memset(map,0,sizeof(*map));
    map->h[1]=1; map->h[2]=PP_SLOTS; map->h[3]=PP_WORDS;
    map->h[4]=EFS_PP_COUNT; map->h[5]=PP_METRICS; map->h[6]=(uint64_t)getpid();
    int ok=0; map->h[7]=now(&ok); if (!ok) map->h[8]=PP_CLOCK;
    /* Reader-only path after setup; retain only the existing writable map.
     * Do not truncate/chmod this file while its producer is alive. */
    if (fchmod(fd,0400)) {
        saved=errno;munmap(map,sizeof(*map));close(fd);unlink(temporary);errno=saved;return -1;
    }
    close(fd);
    __atomic_store_n(&map->h[0],PP_MAGIC,__ATOMIC_RELEASE);
    if (link(temporary,path)) {
        saved=errno;munmap(map,sizeof(*map));unlink(temporary);errno=saved;return -1;
    }
    /* Both names identify only our fixed file. A cleanup failure is a
     * setup failure, never a partially enabled observer. */
    if (unlink(temporary)) {
        saved=errno;munmap(map,sizeof(*map));unlink(path);errno=saved;return -1;
    }
    pp=map; /* startup only; thread creation publishes this pointer */
    return 1;
}
static int claim(void)
{
    if (pp_slot!=-1) return pp_slot;
    /* Bounded scan, one CAS per slot, no retry on a contended slot.
     * Rows are never recycled: thread churn exhausts the observer explicitly. */
    for (unsigned i=0;i<PP_SLOTS;i++) {
        uint64_t empty=0;
        if (__atomic_compare_exchange_n(&pp->row[i][0],&empty,1,0,
                                         __ATOMIC_RELAXED,__ATOMIC_RELAXED)) {
            pp_slot=(int)i; return pp_slot;
        }
    }
    flag(PP_CAPACITY); pp_slot=-2; return -2;
}
static int edit(uint64_t *row)
{
    if (get(row+1)>=UINT64_MAX-2) { flag(PP_OVERFLOW); return 0; }
    /* Full fence before payload stores; release even sequence afterward. */
    __atomic_add_fetch(row+1,1,__ATOMIC_SEQ_CST);
    return 1;
}
static void done(uint64_t *row) { __atomic_add_fetch(row+1,1,__ATOMIC_RELEASE); }
struct efs_put_phase_token efs_put_phase_begin(unsigned phase)
{
    struct efs_put_phase_token t={0};
    if (!pp) return t;
    if (phase>=EFS_PP_COUNT) { flag(PP_INVALID); return t; }
    if (pp_depth>=4) { flag(PP_DEPTH); return t; }
    int slot=claim(); if (slot<0) return t;
    int saved=errno,ok=0;
    uint64_t stamp=now(&ok),*row=pp->row[slot];
    if (!edit(row)) { errno=saved; return t; }
    uint64_t *m=row+2+phase*PP_METRICS;
    add(m,1); add(m+2,1);
    if (!ok) { set(m+19,get(m+19)|PP_CLOCK); flag(PP_CLOCK); }
    done(row);
    t=(struct efs_put_phase_token){stamp,(unsigned)slot,phase,++pp_depth,1,(unsigned)ok};
    errno=saved; return t;
}
void efs_put_phase_end(struct efs_put_phase_token t,int rc)
{
    if (!t.active || !pp) return;
    if (t.slot!=(unsigned)pp_slot || t.phase>=EFS_PP_COUNT || t.depth!=pp_depth) {
        flag(PP_INVALID); return;
    }
    int saved=errno,ok=0; uint64_t end=now(&ok),*row=pp->row[t.slot];
    pp_depth--;
    if (!edit(row)) { errno=saved; return; }
    uint64_t *m=row+2+t.phase*PP_METRICS;
    add(m+1,1);
    if (get(m+2)) set(m+2,get(m+2)-1); else flag(PP_INVALID);
    unsigned result=rc==EFS_OK?0:rc==EFS_ERR_BUSY?1:rc==EFS_ERR_QUOTA?2:
                    rc==EFS_ERR_STALE?3:rc==EFS_ERR_FENCED?4:5;
    add(m+5+result,1);
    if (ok && t.clock_ok && end>=t.start) {
        uint64_t elapsed=end-t.start;
        add(m+3,elapsed); if (get(m+4)<elapsed) set(m+4,elapsed);
        const uint64_t bounds[7]={100000,1000000,10000000,50000000,100000000,500000000,1000000000};
        unsigned bin=0; while (bin<7 && elapsed>=bounds[bin]) bin++;
        add(m+11+bin,1);
    } else { set(m+19,get(m+19)|PP_CLOCK); flag(PP_CLOCK); }
    done(row); errno=saved;
}
#endif
