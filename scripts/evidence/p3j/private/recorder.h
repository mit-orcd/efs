/* Private P3-J instrumentation. No I/O, allocation or host locks on record path.
 * The observation mutex is never held while acquiring a product lock. */
#ifndef P3J_RECORDER_H
#define P3J_RECORDER_H
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <fcntl.h>
#ifndef P3J_CAP
#define P3J_CAP 8192
#endif
#define P3J_PENDING 256
#ifndef P3J_SOURCE_TOKEN
#define P3J_SOURCE_TOKEN "local-control"
#endif
static pthread_mutex_t pj_mu = PTHREAD_MUTEX_INITIALIZER;
static char pj_rows[P3J_CAP][768];
static uint64_t pj_count, pj_dropped, pj_ids, pj_window, pj_active;
struct pj_slot { uint64_t id, term, window; int group, leader, singleton, ready; };
static struct pj_slot pj_slots[P3J_PENDING];
static uint64_t pj_now(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec*1000000000 + t.tv_nsec;
}
static void pj_emit(const char *kind, const char *fmt, ...) {
    /* caller holds pj_mu */
    if (pj_count == P3J_CAP) { pj_dropped++; return; }
    char *p=pj_rows[pj_count];
    int n=snprintf(p,768,"{\"seq\":%llu,\"ns\":%llu,\"kind\":\"%s\",",
        (unsigned long long)pj_count+1,(unsigned long long)pj_now(),kind);
    va_list ap; va_start(ap,fmt); int m=vsnprintf(p+n,768-n,fmt,ap); va_end(ap);
    if(m<0 || m>=768-n-2) { pj_dropped++; return; }
    strcat(p,"}"); pj_count++;
}
static uint64_t pj_arrive(int group, int leader, uint64_t term, int tag,
                           unsigned tickets, uint64_t deadline) {
    pthread_mutex_lock(&pj_mu);
    uint64_t id=++pj_ids; pj_active++;
    unsigned i; for(i=0;i<P3J_PENDING && pj_slots[i].id;i++);
    if(i==P3J_PENDING) pj_dropped++;
    else pj_slots[i]=(struct pj_slot){id,term,0,group,leader,tickets==1 && tag==39,0};
    pj_emit("arrival","\"id\":%llu,\"group\":%d,\"leader\":%d,\"term\":%llu,\"tag\":%d,\"tickets\":%u,\"deadline_ms\":%llu",
        (unsigned long long)id,group,leader,(unsigned long long)term,tag,tickets,(unsigned long long)deadline);
    pthread_mutex_unlock(&pj_mu); return id;
}
static void pj_ready(uint64_t id) {
    if(!id)return;
    pthread_mutex_lock(&pj_mu);
    for(unsigned i=0;i<P3J_PENDING;i++)if(pj_slots[i].id==id)pj_slots[i].ready=1;
    pj_emit("ready","\"arrival\":%llu",(unsigned long long)id);
    pthread_mutex_unlock(&pj_mu);
}
static uint64_t pj_boundary(uint64_t arrival, int group, int leader, uint64_t term, int tag) {
    pthread_mutex_lock(&pj_mu); uint64_t id=++pj_ids, w=++pj_window;
    pj_emit("window_open","\"window\":%llu,\"group\":%d,\"leader\":%d,\"term\":%llu",(unsigned long long)w,group,leader,(unsigned long long)term);
    for(unsigned i=0;i<P3J_PENDING;i++) {
        struct pj_slot *s=&pj_slots[i];
        if(s->id && !s->window && s->singleton && s->ready && s->group==group && s->leader==leader && s->term==term) {
            s->window=w;
            pj_emit("member","\"window\":%llu,\"arrival\":%llu",(unsigned long long)w,(unsigned long long)s->id);
        }
    }
    pj_emit("window_close","\"window\":%llu",(unsigned long long)w);
    pj_emit("proposal","\"id\":%llu,\"arrival\":%llu,\"group\":%d,\"leader\":%d,\"term\":%llu,\"tag\":%d",(unsigned long long)id,(unsigned long long)arrival,group,leader,(unsigned long long)term,tag);
    pthread_mutex_unlock(&pj_mu); return id;
}
static void pj_proposed(uint64_t id, int rc, uint64_t index) {
    pthread_mutex_lock(&pj_mu);
    pj_emit("proposal_result","\"id\":%llu,\"rc\":%d,\"index\":%llu",(unsigned long long)id,rc,(unsigned long long)(rc==0?index:0));
    pthread_mutex_unlock(&pj_mu);
}
static inline void pj_commit(int group, uint64_t index, uint64_t term, int tag) {
    pthread_mutex_lock(&pj_mu);
    pj_emit("commit","\"node\":0,\"boot\":1,\"group\":%d,\"index\":%llu,\"term\":%llu,\"tag\":%d",group,(unsigned long long)index,(unsigned long long)term,tag);
    pthread_mutex_unlock(&pj_mu);
}
static void pj_done(uint64_t id,int rc,uint64_t salt,uint64_t index) {
    if(!id)return;
    pthread_mutex_lock(&pj_mu);
    pj_emit("outcome","\"id\":%llu,\"rc\":%d,\"salt\":%llu,\"index\":%llu",(unsigned long long)id,rc,(unsigned long long)salt,(unsigned long long)index);
    for(unsigned i=0;i<P3J_PENDING;i++)if(pj_slots[i].id==id)pj_slots[i].id=0;
    pj_active--; pthread_mutex_unlock(&pj_mu);
}
static void pj_dump(FILE *f) {
    pthread_mutex_lock(&pj_mu);
    fprintf(f,"{\"kind\":\"start\",\"version\":1,\"pid\":%d,\"capacity\":%d,\"source_token\":\"%s\"}\n",(int)getpid(),P3J_CAP,P3J_SOURCE_TOKEN);
    for(uint64_t i=0;i<pj_count;i++)fprintf(f,"%s\n",pj_rows[i]);
    fprintf(f,"{\"kind\":\"end\",\"events\":%llu,\"dropped\":%llu,\"active\":%llu}\n",(unsigned long long)pj_count,(unsigned long long)pj_dropped,(unsigned long long)pj_active);
    pthread_mutex_unlock(&pj_mu);
}
#ifdef EFS_PRIVATE_P3J_OUTPUT
__attribute__((destructor)) static void pj_finish(void) {
    char path[4096]; int n=snprintf(path,sizeof(path),"%s.%d.jsonl",EFS_PRIVATE_P3J_OUTPUT,(int)getpid());
    if(n<0 || n>=(int)sizeof(path))return;
    int fd=open(path,O_WRONLY|O_CREAT|O_EXCL,0600); if(fd<0)return;
    FILE *f=fdopen(fd,"w"); if(!f){close(fd);return;} pj_dump(f); fclose(f);
}
#endif
#endif
