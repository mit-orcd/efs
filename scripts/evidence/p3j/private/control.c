/* Deterministic recorder controls, NOT a live host or real workload. */
#include "recorder.h"
#include <stdlib.h>
static uint64_t committed;
static uint64_t arrival(int tag,unsigned count,uint64_t seq) {
    uint64_t id=pj_arrive(0,0,1,tag,count,123456);
    pthread_mutex_lock(&pj_mu);
    for(unsigned i=0;i<count;i++)pj_emit("ticket","\"arrival\":%llu,\"ordinal\":%u,\"session\":\"fixture\",\"epoch\":1,\"ticket_seq\":%llu,\"ino\":1,\"inode_gen\":1,\"ci\":0,\"bytes\":524288,\"object\":%llu,\"hash\":\"fixture\"",(unsigned long long)id,i,(unsigned long long)seq+i,(unsigned long long)seq+i);
    pthread_mutex_unlock(&pj_mu);return id;
}
static void submit(uint64_t id,int tag,uint64_t index,int term,int rc) {
    uint64_t p=pj_boundary(id,0,0,term,tag);
    /* Solo Raft can commit synchronously before proposal returns. */
    if(!rc){pj_commit(0,index,term,tag);if(index>committed)committed=index;}
    pj_proposed(p,rc,index);
}
static pthread_mutex_t barrier_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t barrier_cv=PTHREAD_COND_INITIALIZER;
static unsigned waiting;
static void *concurrent(void *arg) {
    uint64_t seq=(uintptr_t)arg,id=arrival(39,1,seq);pj_ready(id);
    pthread_mutex_lock(&barrier_mu);
    if(++waiting==2)pthread_cond_broadcast(&barrier_cv);
    while(waiting<2)pthread_cond_wait(&barrier_cv,&barrier_mu);
    pthread_mutex_unlock(&barrier_mu);
    uint64_t p=pj_boundary(id,0,0,1,39);pj_commit(0,seq,1,39);pj_proposed(p,0,seq);pj_done(id,0,1,seq);
    return NULL;
}
int main(int argc,char **argv) {
    int mode=argc>1?atoi(argv[1]):0;
    pthread_mutex_lock(&pj_mu);
    pj_emit("core_open","\"node\":0,\"boot\":1,\"group\":0,\"commit\":0,\"applied\":0,\"snap\":0");
    pthread_mutex_unlock(&pj_mu);
    uint64_t a=0,b=0;
    if(mode==10) {
        pthread_t threads[2];
        for(uintptr_t i=0;i<2;i++)if(pthread_create(&threads[i],NULL,concurrent,(void *)(i+1)))return 2;
        for(unsigned i=0;i<2;i++)pthread_join(threads[i],NULL);
        committed=2;goto finish;
    }
    a=arrival(39,1,1);
    if(mode==8) {
        for(unsigned i=0;i<P3J_CAP;i++)pj_ready(a);
        pj_done(a,-1,0,0);pj_dump(stdout);return 0;
    }
    if(mode==9) {
        for(unsigned i=0;i<P3J_PENDING;i++)arrival(39,1,i+2);
        pj_dump(stdout);return 0;
    }
    if(mode==1) { /* existing batch is separate from singleton model */
        pj_done(a,-1,0,0);a=arrival(90,2,1);pj_ready(a);
        submit(a,90,1,1,0);pj_done(a,0,3,1);
    } else if(mode==2) { /* timed out after accepted proposal, no commit */
        pj_ready(a);uint64_t p=pj_boundary(a,0,0,1,39);pj_proposed(p,0,1);
        pthread_mutex_lock(&pj_mu);
        pj_emit("wait","\"arrival\":%llu,\"state\":\"timeout\",\"end_us\":10,\"cap_us\":20",(unsigned long long)a);
        pthread_mutex_unlock(&pj_mu);pj_done(a,-7,0,1);
    } else if(mode==3) { /* changed leader term cannot use old cohort */
        pj_ready(a);submit(a,39,1,2,0);pj_done(a,0,1,1);
    } else if(mode==4) { /* refused before propose */
        pj_done(a,-1,0,0);
    } else if(mode==5) { /* duplicate retry identity, independent attempts */
        pj_ready(a);submit(a,39,1,1,0);pj_done(a,0,1,1);
        b=arrival(39,1,1);pj_ready(b);submit(b,39,2,1,0);pj_done(b,0,1,2);
    } else if(mode==6) { /* no quorum/pressure refusal at proposal */
        pj_ready(a);submit(a,39,0,1,-7);pj_done(a,-7,0,0);
    } else {
        b=arrival(39,1,2);pj_ready(a);
        if(mode!=7)pj_ready(b); /* not-yet-ready arrival excluded */
        submit(a,39,1,1,0);pj_done(a,0,1,1);
        if(mode==7)pj_ready(b);
        submit(b,39,2,1,0);pj_done(b,0,1,2);
        pj_commit(0,2,1,39); /* legitimate repeated callback */
        pj_commit(0,3,1,91);pj_commit(0,4,1,0);pj_commit(0,5,1,254);committed=5;
    }
finish:
    pthread_mutex_lock(&pj_mu);
    pj_emit("core_close","\"node\":0,\"boot\":1,\"group\":0,\"commit\":%llu,\"applied\":%llu,\"snap\":0",(unsigned long long)committed,(unsigned long long)committed);
    pthread_mutex_unlock(&pj_mu);
    pj_dump(stdout);return 0;
}
