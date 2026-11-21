#ifndef EFS_PUT_PHASE_SNAPSHOT_H
#define EFS_PUT_PHASE_SNAPSHOT_H
#include "put_phase_layout.h"
#include <string.h>
struct pp_snapshot {
    uint64_t pid,start_ns,flags,claimed,skipped,invalid,attempts;
    uint64_t phase[PP_PHASES][PP_METRICS];
};
static inline uint64_t pp_load(const uint64_t *p)
{ return __atomic_load_n(p,__ATOMIC_RELAXED); }
static inline void pp_sum(struct pp_snapshot *out,uint64_t *at,uint64_t value)
{
    if (UINT64_MAX-*at<value) { *at=UINT64_MAX; out->flags|=PP_OVERFLOW; }
    else *at+=value;
}
/* Native atomic reader, used both in-process tests and by the external reader
 * over the shared mmap. No non-atomic read of producer-owned words. A bounded
 * seqlock read may skip a row; it never retries until the writer is idle. */
static inline int pp_snapshot_read(const struct pp_file *src,uint64_t pid,struct pp_snapshot *out)
{
    memset(out,0,sizeof(*out));
    if (__atomic_load_n(src->h,__ATOMIC_ACQUIRE)!=PP_MAGIC ||
        pp_load(src->h+1)!=1 || pp_load(src->h+2)!=PP_SLOTS ||
        pp_load(src->h+3)!=PP_WORDS || pp_load(src->h+4)!=PP_PHASES ||
        pp_load(src->h+5)!=PP_METRICS || !pid || pp_load(src->h+6)!=pid)
        return -1;
    out->pid=pid;out->start_ns=pp_load(src->h+7);out->flags=pp_load(src->h+8);
    for(unsigned i=0;i<PP_SLOTS;i++) {
        const uint64_t *row=src->row[i]; uint64_t copy[PP_WORDS]; int stable=0;
        for(unsigned attempt=0;attempt<3;attempt++) {
            out->attempts++;
            uint64_t before=__atomic_load_n(row+1,__ATOMIC_ACQUIRE);
            for(unsigned j=0;j<PP_WORDS;j++)copy[j]=pp_load(row+j);
            __atomic_thread_fence(__ATOMIC_ACQUIRE);
            uint64_t after=__atomic_load_n(row+1,__ATOMIC_RELAXED);
            /* Claim is monotonic and precedes the first payload update. */
            if(!(before&1) && before==after && before==copy[1] && copy[0]==pp_load(row)) {
                stable=1;break;
            }
        }
        if(!stable){out->skipped++;continue;}
        if(!copy[0])continue;
        if(copy[0]!=1){out->invalid++;continue;}
        out->claimed++;
        for(unsigned phase=0;phase<PP_PHASES;phase++) {
            const uint64_t *m=copy+2+phase*PP_METRICS;
            if(m[1]>m[0] || m[2]!=m[0]-m[1])out->invalid++;
            for(unsigned n=0;n<PP_METRICS;n++) {
                if(n==4) { if(m[n]>out->phase[phase][n])out->phase[phase][n]=m[n]; }
                else if(n==19)out->phase[phase][n]|=m[n];
                else pp_sum(out,&out->phase[phase][n],m[n]);
            }
        }
    }
    out->flags|=pp_load(src->h+8);
    return 0;
}
#endif
