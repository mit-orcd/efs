/* Diagnostic-only, fixed storage; operation path does no I/O or allocation.
 * Dump only after admission workers are joined. Never install signal handlers.
 * Slot contents are immutable after release-publishing ready. */
#ifndef ENOMEM_TERMINAL_H
#define ENOMEM_TERMINAL_H
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
#define ENOMEM_CAP 1024
struct enomem_context {
    struct enomem_context *previous;
    uint64_t request, size, ino;
    unsigned stage, site;
    int cause;
};
/* stage: 0 unknown, 1 reservation/TLS, 2 dcache flush, 3 REPORT */
void enomem_pressure(unsigned stage, uint64_t ino, int rc);
void enomem_dump(FILE *out,int workers_joined);
#ifdef EFS_ENOMEM_DIAGNOSTIC_IMPLEMENTATION
struct enomem_record { uint64_t request,size,ino; unsigned stage,site; int cause,rc; };
static struct { struct enomem_record row; unsigned ready; } enomem_rows[ENOMEM_CAP];
static uint64_t enomem_requests, enomem_finished, enomem_total, enomem_other;
static __thread struct enomem_context *enomem_current;
void enomem_pressure(unsigned stage,uint64_t ino,int rc)
{
    if (enomem_current && rc) {
        enomem_current->stage=stage; enomem_current->ino=ino;
        enomem_current->cause=rc;
    }
}
static void enomem_begin(struct enomem_context *c,uint64_t size)
{
    *c=(struct enomem_context){.previous=enomem_current,.size=size,
        .request=__atomic_add_fetch(&enomem_requests,1,__ATOMIC_RELAXED)};
    enomem_current=c;
}
static int enomem_end(struct enomem_context *c,int rc)
{
    if (rc==-ENOMEM) {
        uint64_t slot=__atomic_fetch_add(&enomem_total,1,__ATOMIC_RELAXED);
        if (slot<ENOMEM_CAP) {
            enomem_rows[slot].row=(struct enomem_record){c->request,c->size,c->ino,
                c->stage,c->site,c->cause,rc};
            __atomic_store_n(&enomem_rows[slot].ready,1,__ATOMIC_RELEASE);
        }
    } else if(rc) __atomic_fetch_add(&enomem_other,1,__ATOMIC_RELAXED);
    enomem_current=c->previous;
    __atomic_fetch_add(&enomem_finished,1,__ATOMIC_RELEASE);
    return rc;
}
/* Explicit collector hook, not called by the operation path. Caller must join
 * workers and certify quiescence; absent/false certificate is incomplete. */
void enomem_dump(FILE *out,int workers_joined)
{
    uint64_t requests=__atomic_load_n(&enomem_requests,__ATOMIC_ACQUIRE);
    uint64_t finished=__atomic_load_n(&enomem_finished,__ATOMIC_ACQUIRE);
    uint64_t total=__atomic_load_n(&enomem_total,__ATOMIC_ACQUIRE);
    uint64_t retained=0;
    for(unsigned i=0;i<ENOMEM_CAP;i++) {
        if(!__atomic_load_n(&enomem_rows[i].ready,__ATOMIC_ACQUIRE)) continue;
        struct enomem_record r=enomem_rows[i].row;
        fprintf(out,"{\"type\":\"enomem\",\"request\":%llu,\"size\":%llu,\"ino\":%llu,\"stage\":%u,\"site\":%u,\"cause\":%d,\"rc\":%d}\n",
          (unsigned long long)r.request,(unsigned long long)r.size,(unsigned long long)r.ino,r.stage,r.site,r.cause,r.rc);
        retained++;
    }
    fprintf(out,"{\"type\":\"summary\",\"schema\":1,\"joined\":%d,\"requests\":%llu,\"finished\":%llu,\"total\":%llu,\"retained\":%llu,\"dropped\":%llu,\"other_errors\":%llu}\n",
      !!workers_joined,(unsigned long long)requests,(unsigned long long)finished,
      (unsigned long long)total,(unsigned long long)retained,
      (unsigned long long)(total>ENOMEM_CAP?total-ENOMEM_CAP:0),
      (unsigned long long)__atomic_load_n(&enomem_other,__ATOMIC_RELAXED));
}
#endif
#endif
