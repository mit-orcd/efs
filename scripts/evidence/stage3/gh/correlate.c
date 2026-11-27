/* Instrumentation-only fixed observer. Never a product authority or deadline. */
#include "stage3_h_config.h"
#include "stage3_h.h"
#include "blake3.h"
#include <stdatomic.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <netinet/in.h>
#ifndef GHH_CAPACITY
#define GHH_CAPACITY 65536u
#endif
struct row { atomic_uint ready; uint64_t ns,thread,ref,x[6]; unsigned kind; unsigned char hash[32]; };
static struct row rows[GHH_CAPACITY];
static atomic_uint count,lost,closed,active,threads;
static _Thread_local uint64_t current,thread,last_send;
static _Thread_local int suppressed;
static int output=-1;
/* Fixed, non-recycling table. Same directed endpoints on a different socket
 * refuse the capture, rather than reusing an ordinal across TCP lifetimes. */
#define GHH_STREAMS 4096u
struct stream { atomic_uint state, busy, pending; unsigned char endpoints[38];
    uint64_t device, inode, cookie, ordinal; int incoming; };
static struct stream streams[GHH_STREAMS];
static unsigned send_slots[GHH_CAPACITY];
static uint64_t emit(unsigned kind,uint64_t ref,const uint64_t x[6],const unsigned char *hash)
{
    int saved=errno;uint64_t id=0;
    atomic_fetch_add(&active,1);
    if(atomic_load(&closed))goto done;
    unsigned slot=atomic_load(&count);
    for(unsigned i=0;i<32;i++) {
        if(slot>=GHH_CAPACITY)break;
        if(!atomic_compare_exchange_weak(&count,&slot,slot+1))continue;
        struct row *r=&rows[slot];struct timespec t;
        if(clock_gettime(CLOCK_MONOTONIC,&t)){atomic_store(&lost,1);t.tv_sec=0;t.tv_nsec=0;}
        if(!thread)thread=atomic_fetch_add(&threads,1)+1;
        r->ns=(uint64_t)t.tv_sec*1000000000ull+(uint64_t)t.tv_nsec;
        r->thread=thread;r->kind=kind;r->ref=ref;
        if(x)memcpy(r->x,x,sizeof(r->x));
        if(hash)memcpy(r->hash,hash,32);
        atomic_store_explicit(&r->ready,1,memory_order_release);
        id=slot+1;goto done;
    }
    atomic_store(&lost,1);
done:
    atomic_fetch_sub(&active,1);errno=saved;return id;
}
uint64_t ghh_current(void){return current;}
void ghh_suppress(int delta)
{suppressed+=delta;if(suppressed<0 || suppressed>16)atomic_store(&lost,1);}
int ghh_observe_raw(void)
{return !suppressed && (!current || rows[current-1].x[0]!=GHH_SERVER);}
void ghh_dependency(uint64_t waiter)
{uint64_t x[6]={current,0,0,0,0,0};emit(11,waiter,x,NULL);}
void ghh_depends_on(uint64_t owner)
{uint64_t x[6]={owner,0,0,0,0,0};emit(11,current,x,NULL);}
struct ghh_scope ghh_begin(unsigned kind,uint64_t ino,uint64_t parent)
{
    uint64_t x[6]={kind,ino,0,0,0,0};
    struct ghh_scope s={emit(1,parent?parent:current,x,NULL),current,NULL};
    current=s.id;return s;
}
void ghh_end(struct ghh_scope *s,int rc)
{
    if(!s->id)return;
    uint64_t x[6]={(uint64_t)(int64_t)rc,0,0,0,0,0};
    if(current!=s->id)atomic_store(&lost,1);
    emit(2,s->id,x,NULL);current=s->previous;s->id=0;
}
void ghh_cleanup(struct ghh_scope *s){ghh_end(s,s->result?*s->result:0);}
uint64_t ghh_file(uint64_t export_id,uint64_t ino,uint64_t generation,
              const unsigned char *uuid,uint64_t epoch,uint64_t seq)
{
    unsigned char hash[32]={0};if(uuid)memcpy(hash,uuid,16);
    uint64_t x[6]={export_id,ino,generation,epoch,seq,0};
    return emit(3,current,x,hash);
}
void ghh_outcome(uint64_t binding,unsigned phase,int confirmed,int rc)
{uint64_t x[6]={phase,(uint64_t)confirmed,(uint64_t)(int64_t)rc,0,0,0};emit(10,binding,x,NULL);}
/* 4=proposal result, 5=committed callback. Failed proposals never become commits. */
void ghh_entry(unsigned kind,uint64_t group,uint64_t index,uint64_t term,uint64_t tag,int rc)
{
    uint64_t x[6]={group,index,term,tag,(uint64_t)(int64_t)rc,0};emit(kind,current,x,NULL);
}
/* Canonical endpoint bytes, not sockaddr padding. No DNS, no payload retention.
 * IPv4/IPv6 and the existing TCP control socket also identify RDMA connections.
 * Unknown endpoints or payloads above 1 MiB make the capture unusable. */
static int endpoint(int fd,int peer,unsigned char out[19])
{
    struct sockaddr_storage a; socklen_t n=sizeof(a);memset(&a,0,sizeof(a));memset(out,0,19);
    if((peer?getpeername(fd,(struct sockaddr*)&a,&n):getsockname(fd,(struct sockaddr*)&a,&n)))return -1;
    if(a.ss_family==AF_INET){struct sockaddr_in *v=(void*)&a;out[0]=4;memcpy(out+1,&v->sin_port,2);memcpy(out+3,&v->sin_addr,4);}
    else if(a.ss_family==AF_INET6){struct sockaddr_in6 *v=(void*)&a;out[0]=6;memcpy(out+1,&v->sin6_port,2);memcpy(out+3,&v->sin6_addr,16);}
    else return -1;
    return 0;
}
static unsigned stream_begin(int fd,int incoming,const unsigned char endpoints[38],uint64_t *ordinal)
{
    struct stat st;uint64_t cookie=0;
    if(fstat(fd,&st))goto fail;
#ifdef SO_COOKIE
    socklen_t size=sizeof(cookie);
    if(getsockopt(fd,SOL_SOCKET,SO_COOKIE,&cookie,&size) || size!=sizeof(cookie) || !cookie)goto fail;
#else
    /* No portable socket-lifetime identity: refuse, never weaken the join. */
    goto fail;
#endif
    unsigned hash=2166136261u;
    for(unsigned i=0;i<38;i++)hash=(hash^endpoints[i])*16777619u;
    hash^=(unsigned)incoming;
    for(unsigned probe=0;probe<GHH_STREAMS;probe++) {
        unsigned slot=(hash+probe)%GHH_STREAMS;struct stream *v=&streams[slot];
        unsigned state=atomic_load_explicit(&v->state,memory_order_acquire);
        if(!state) {
            unsigned empty=0;
            if(atomic_compare_exchange_strong(&v->state,&empty,1)) {
                memcpy(v->endpoints,endpoints,38);v->incoming=incoming;
                v->device=st.st_dev;v->inode=st.st_ino;v->cookie=cookie;
                atomic_store_explicit(&v->state,2,memory_order_release);state=2;
            } else state=empty;
        }
        /* Do not skip an initializing slot and create a duplicate identity. */
        if(state==1)goto fail;
        if(v->incoming!=incoming || memcmp(v->endpoints,endpoints,38))continue;
        if(v->device!=(uint64_t)st.st_dev || v->inode!=(uint64_t)st.st_ino || v->cookie!=cookie)goto fail;
        unsigned idle=0;
        if(!atomic_compare_exchange_strong(&v->busy,&idle,1))goto fail;
        if(v->ordinal==UINT64_MAX){atomic_store(&v->busy,0);goto fail;}
        *ordinal=++v->ordinal;return slot+1;
    }
fail:
    atomic_store(&lost,1);return 0;
}
static unsigned wire_hash(int fd,int incoming,unsigned type,const void *p,size_t n,const void *q,size_t m,unsigned char hash[32],uint64_t *ordinal)
{
    int saved=errno;unsigned char endpoints[38],ty=(unsigned char)type,number[8];unsigned slot=0;
    memset(hash,0,32);*ordinal=0;
    if(type>255 || n>1048576 || m>1048576-n || (n&&!p) || (m&&!q) ||
       endpoint(fd,incoming,endpoints) || endpoint(fd,!incoming,endpoints+19)) {atomic_store(&lost,1);goto done;}
    slot=stream_begin(fd,incoming,endpoints,ordinal);if(!slot)goto done;
    for(unsigned i=0;i<8;i++)number[i]=(unsigned char)(*ordinal>>(8*i));
    blake3_hasher h;blake3_hasher_init(&h);blake3_hasher_update(&h,endpoints,sizeof(endpoints));
    blake3_hasher_update(&h,number,sizeof(number));blake3_hasher_update(&h,&ty,1);
    if(n)blake3_hasher_update(&h,p,n);
    if(m)blake3_hasher_update(&h,q,m);
    blake3_hasher_finalize(&h,hash,32);
done:
    errno=saved;return slot;
}
uint64_t ghh_send(int fd,unsigned type,const void *p,size_t n,const void *q,size_t m)
{
    unsigned char hash[32];uint64_t ordinal;
    unsigned slot=wire_hash(fd,0,type,p,n,q,m,hash,&ordinal);
    uint64_t x[6]={type,n+m,ordinal,0,0,0};last_send=emit(6,current,x,hash);
    if(last_send)send_slots[last_send-1]=slot;
    else if(slot)atomic_store(&streams[slot-1].busy,0);
    return last_send;
}
void ghh_sent(uint64_t id,int rc)
{
    uint64_t x[6]={(uint64_t)(int64_t)rc,0,0,0,0,0};
    if(id){emit(7,id,x,NULL);unsigned slot=send_slots[id-1];if(slot){atomic_store(&streams[slot-1].pending,rc?0:(unsigned)id);atomic_store(&streams[slot-1].busy,0);}}
}
struct ghh_scope ghh_receive(int fd,unsigned type,const void *p,size_t n)
{
    unsigned char hash[32];uint64_t ordinal;
    unsigned slot=wire_hash(fd,1,type,p,n,NULL,0,hash,&ordinal);
    uint64_t x[6]={GHH_SERVER,0,type,n,ordinal,0};
    struct ghh_scope s={emit(1,0,x,hash),current,NULL};current=s.id;
    if(slot)atomic_store(&streams[slot-1].busy,0);
    return s;
}
/* kind 1 = synchronous reply wait; 2 = exact accepted WB-job completion wait.
 * Elapsed call time includes runnable time: it is not perf sched sleep time. */
uint64_t ghh_wait(unsigned kind,uint64_t target)
{if(!current)return 0;uint64_t x[6]={kind,target?target:last_send,0,0,0,0};return emit(8,current,x,NULL);}
/* A reply belongs to a socket's pending request, never a thread's most recent
 * send: PUT sends on several connections before harvesting replies. */
uint64_t ghh_reply_wait(int fd)
{
    int saved=errno;unsigned char endpoints[38];uint64_t target=0;
    if(endpoint(fd,0,endpoints) || endpoint(fd,1,endpoints+19))goto done;
    for(unsigned i=0;i<GHH_STREAMS;i++) {
        struct stream *v=&streams[i];
        if(atomic_load_explicit(&v->state,memory_order_acquire)!=2 || v->incoming || memcmp(v->endpoints,endpoints,38))continue;
        struct stat st;uint64_t cookie=0;
        if(fstat(fd,&st))goto fail;
#ifdef SO_COOKIE
        socklen_t size=sizeof(cookie);
        if(getsockopt(fd,SOL_SOCKET,SO_COOKIE,&cookie,&size) || size!=sizeof(cookie))goto fail;
#endif
        if(v->device!=(uint64_t)st.st_dev || v->inode!=(uint64_t)st.st_ino || v->cookie!=cookie)goto fail;
        target=atomic_exchange(&v->pending,0);break;
    }
    goto done;
fail:
    atomic_store(&lost,1);
done:
    errno=saved;
    /* No pending request includes the excluded CLIENT_HELLO exchange. */
    return current && target ? ghh_wait(1,target) : 0;
}
void ghh_waited(uint64_t id,int rc)
{uint64_t x[6]={(uint64_t)(int64_t)rc,0,0,0,0,0};if(id)emit(9,id,x,NULL);}
int ghh_cond_wait(pthread_cond_t *c,pthread_mutex_t *m,uint64_t target)
{uint64_t id=ghh_wait(2,target);int rc=pthread_cond_wait(c,m);ghh_waited(id,rc);return rc;}
static void hex(const unsigned char *in,size_t n,char *out)
{for(size_t i=0;i<n;i++)snprintf(out+2*i,3,"%02x",in[i]);}
static void after_fork(void)
{atomic_store(&closed,1);if(output>=0)close(output);output=-1;}
static void __attribute__((constructor)) start(void)
{
    char path[4096],host[256]={0},hosthex[513]={0};
    if(gethostname(host,sizeof(host)-1))atomic_store(&lost,1);
    hex((void*)host,strlen(host),hosthex);
    int n=snprintf(path,sizeof(path),"%s.h.%ld.jsonl",GH_OUTPUT,(long)getpid());
    if(n<0 || (size_t)n>=sizeof(path)){atomic_store(&lost,1);return;}
    output=open(path,O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW,0600);
    if(output<0){atomic_store(&lost,1);return;}
    for(unsigned i=0;i<GHH_CAPACITY;i++)atomic_init(&rows[i].ready,0);
    if(pthread_atfork(NULL,NULL,after_fork))atomic_store(&lost,1);
    if(dprintf(output,"{\"kind\":\"start\",\"schema\":2,\"session\":\"%s\",\"source\":\"%s\",\"host\":\"%s\",\"pid\":%ld,\"capacity\":%u}\n",GH_SESSION,GH_SOURCE,hosthex,(long)getpid(),GHH_CAPACITY)<0)atomic_store(&lost,1);
}
static void __attribute__((destructor)) finish(void)
{
    atomic_store(&closed,1);unsigned incomplete=atomic_load(&active)!=0,n=atomic_load(&count);
    if(output<0)return;
    for(unsigned i=0;i<n;i++) {
        struct row *r=&rows[i];char h[65]={0};
        if(!atomic_load_explicit(&r->ready,memory_order_acquire)){incomplete++;continue;}hex(r->hash,32,h);
        if(dprintf(output,"{\"seq\":%u,\"kind\":%u,\"thread\":%llu,\"ns\":%llu,\"ref\":%llu,\"x\":[%llu,%llu,%llu,%llu,%llu,%llu],\"hash\":\"%s\"}\n",i+1,r->kind,(unsigned long long)r->thread,(unsigned long long)r->ns,(unsigned long long)r->ref,(unsigned long long)r->x[0],(unsigned long long)r->x[1],(unsigned long long)r->x[2],(unsigned long long)r->x[3],(unsigned long long)r->x[4],(unsigned long long)r->x[5],h)<0)incomplete++;
    }
    dprintf(output,"{\"kind\":\"end\",\"events\":%u,\"lost\":%u,\"incomplete\":%u}\n",n,atomic_load(&lost),incomplete);close(output);
}
