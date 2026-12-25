/* rpcwire.so - LD_PRELOAD client-side RPC wire logger for EFS #649 follow-up 3.
 * From grok-4's S1 run (board thread 649); this run buffers the log and reads receive buffers safely. Built: cc -O2 -shared -fPIC rpcwire.c -o rpcwire.so -ldl -libverbs
 *
 * Loaded into efs-fuse (the mount client). Logs every EFS frame the client
 * sends to a member and every frame it receives, with CLOCK_MONOTONIC ns
 * (system-wide on Linux, so comparable with the workload's call windows and
 * with member sync logs), the kernel thread id, the connection and the peer.
 * No product change: only libc / libibverbs entry points are interposed.
 *
 * TCP : sends go through writev (no deadline) or sendmsg (deadline set)
 *       (src/common/protocol.c send_iov); receives through recv()
 *       (src/common/network.c efs_recv_all). Frames are reassembled per fd.
 * RDMA: sends are IBV_WR_SEND work requests posted through the verbs context
 *       ops table (ibv_post_send is a static inline, so the ops table is
 *       wrapped when ibv_create_qp returns); receives are completions from
 *       ibv_poll_cq on buffers recorded at ibv_post_recv. Each RDMA message
 *       carries a 32-byte "EFSG" envelope (include/efs/rdma_message.h)
 *       followed by the same [u32be nlen][u8 type][payload] frame.
 * Frame: [u32be nlen][u8 type][nlen-1 payload] (include/efs/wire.h).
 *
 * Log line (one per frame):
 *   <ns> <tid> <S|R> <tcp|rdma> <conn> <peer> <type> <len> <tag> <sub> <probe> <ino> <hexname|->
 * tag/sub: RAFT_MKFS (95) body[1]=command tag, body[2]=SESSION sub; else -1.
 * probe: CREATE_RETAINED probe byte, else -1. ino/name: decoded where the
 * request carries them (native-endian inode structs, big-endian raw commands).
 *
 * Environment: RPCWIRE_LOG=<path prefix> (file is <prefix>.<pid>),
 *              RPCWIRE_PORT_MIN / RPCWIRE_PORT_MAX (TCP member ports, default 0..65535).
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdarg.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <pthread.h>
#include <time.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <sys/syscall.h>
#include <netinet/in.h>
#include <arpa/inet.h>

/* ---------- logging ---------- */
static int logfd = -2;
static pthread_mutex_t logmu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t now_ns(void){ struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec; }
static pid_t tid(void){ return (pid_t)syscall(SYS_gettid); }
static ssize_t (*real_write)(int,const void*,size_t);
static char logbuf[4u<<20]; static size_t logn;
static void flush_locked(void){
    if (!real_write) real_write = dlsym(RTLD_NEXT,"write");
    if (logfd >= 0 && logn){ ssize_t w = real_write(logfd,logbuf,logn); (void)w; }
    logn=0;
}
/* a posted buffer may be unmapped by the time its completion is read (seen: SIGSEGV under 48 ranks) */
static int peek(void *to, uintptr_t from, size_t n){
    struct iovec l={to,n}, r={(void*)from,n};
    return process_vm_readv(getpid(),&l,1,&r,1,0)==(ssize_t)n;
}
static void logline(const char *fmt, ...){
    if (logfd == -2) {
        const char *p = getenv("RPCWIRE_LOG");
        if (!p) { logfd = -1; }
        else { char path[512]; snprintf(path,sizeof path,"%s.%d",p,(int)getpid());
               logfd = open(path,O_WRONLY|O_CREAT|O_APPEND|O_CLOEXEC,0644); }
    }
    if (logfd < 0) return;
    char buf[1024]; va_list ap; va_start(ap,fmt); int n=vsnprintf(buf,sizeof buf,fmt,ap); va_end(ap);
    if (n<=0) return; if (n>(int)sizeof buf) n=sizeof buf;
    pthread_mutex_lock(&logmu);
    if (logn + (size_t)n > sizeof logbuf) flush_locked();
    memcpy(logbuf+logn,buf,(size_t)n); logn+=(size_t)n;
    static uint64_t last; uint64_t t=now_ns(); if (t-last > 1000000000ull){ flush_locked(); last=t; } /* an _exit() loses at most 1 s */
    pthread_mutex_unlock(&logmu);
}
__attribute__((destructor)) static void logend(void){ pthread_mutex_lock(&logmu); flush_locked(); pthread_mutex_unlock(&logmu); }

/* pending LOOKUP/CREATE sends per connection, to name their replies (which carry the inode) */
typedef struct pend_s { char chan[8]; unsigned long long conn; int type; char name[520]; struct pend_s *next; } pend_t;
static pend_t *pends; static pthread_mutex_t pmu = PTHREAD_MUTEX_INITIALIZER;
static pend_t *pend_push(const char *chan, unsigned long long conn, int type, const char *name){
    pend_t *p=calloc(1,sizeof *p); strcpy(p->chan,chan); p->conn=conn; p->type=type; strncpy(p->name,name,519);
    pthread_mutex_lock(&pmu); p->next=pends; pends=p; pthread_mutex_unlock(&pmu); return p; }
static pend_t *pend_pop(const char *chan, unsigned long long conn, int type){
    pthread_mutex_lock(&pmu); pend_t **pp=&pends, *r=NULL;
    /* oldest matching: list is newest-first, so walk to the last match */
    pend_t **last=NULL; for(; *pp; pp=&(*pp)->next) if((*pp)->conn==conn && (*pp)->type==type && !strcmp((*pp)->chan,chan)) last=pp;
    if(last){ r=*last; *last=r->next; }
    pthread_mutex_unlock(&pmu); return r; }
/* ---------- decoding ---------- */
static uint32_t be32(const uint8_t*p){ return ((uint32_t)p[0]<<24)|((uint32_t)p[1]<<16)|((uint32_t)p[2]<<8)|p[3]; }
static uint64_t be64(const uint8_t*p){ return ((uint64_t)be32(p)<<32)|be32(p+4); }
static uint64_t nat64(const uint8_t*p){ uint64_t v; memcpy(&v,p,8); return v; }
static void hexname(const uint8_t*p, size_t max, char*out){
    size_t n=0; while(n<max && p[n]) n++;
    if(!n){ strcpy(out,"-"); return; }
    for(size_t i=0;i<n;i++) sprintf(out+2*i,"%02x",p[i]);
    out[2*n]=0;
}
static void emit(uint64_t ns, char dir, const char *chan, unsigned long long conn, const char *peer,
                 const uint8_t *f, uint32_t flen){
    if (flen < 5) return;
    uint32_t nlen = be32(f);
    if (nlen == 0 || 4u + nlen != flen) { /* not a whole frame */ }
    uint8_t type = f[4]; const uint8_t *pl = f+5; uint32_t plen = flen>=5 ? flen-5 : 0;
    int tag=-1, sub=-1, probe=-1; long long ino=-1; char name[520]; strcpy(name,"-");
    pend_t *pt = NULL;
    if (dir=='S') {
        switch(type){
        case 43: /* INODE_LOOKUP: parent@8, name@16 */
            if (plen>=16+1){ ino=(long long)nat64(pl+8); hexname(pl+16, plen-16<256?plen-16:256, name);} break;
        case 47: /* INODE_GETATTR: ino@8 */
            if (plen>=16) ino=(long long)nat64(pl+8); break;
        case 125: /* CREATE_RETAINED: parent@8, name@16, probe@4444 */
            if (plen>=17){ ino=(long long)nat64(pl+8); hexname(pl+16,256,name);} 
            if (plen>4444) probe=pl[4444];
            break;
        case 6: /* PUT_CHUNK: upload header, ticket@8, ticket.ino@28 BE */
            if (plen>=8+36) ino=(long long)be64(pl+8+28); break;
        case 67: /* REPORT_CHUNKS: first chunk rec at 16, ino native at 0 */
            if (plen>=24) ino=(long long)nat64(pl+16); break;
        case 95: /* RAFT_MKFS: body[0]=group, body[1]=tag */
            if (plen>=2) tag=pl[1];
            if (plen>=3 && tag==9) sub=pl[2];
            if (tag==9 && plen>=1+46 && (sub==16||sub==17||sub==12)) ino=(long long)be64(pl+1+38);
            else if (tag==9 && plen>=1+38 && sub==23) ino=(long long)be64(pl+1+30);
            else if ((tag==112||tag==108||tag==110) && plen>=38) ino=(long long)be64(pl+30);
            else if ((tag==39||tag==42||tag==40) && plen>=2+36) ino=(long long)be64(pl+2+28);
            else if ((tag==90||tag==91) && plen>=4+36) ino=(long long)be64(pl+4+28);
            break;
        default: break;
        }
    }
    if (dir=='S' && (type==43 || type==125)) pt = pend_push(chan, conn, type, name);
    if (dir=='R' && (type==44 || type==126)) {
        /* LOOKUP / CREATE_RETAINED reply: efs_msg_inode_reply, inode.ino at payload+8 (native) */
        pend_t *q = pend_pop(chan, conn, type==44 ? 43 : 125);
        if (q) { if (plen>=16) ino=(long long)nat64(pl+8); strcpy(name,q->name); free(q); }
    }
    (void)pt;
    logline("%llu %d %c %s %llu %s %u %u %d %d %d %lld %s\n",(unsigned long long)ns,(int)tid(),dir,chan,conn,
            peer,type,plen,tag,sub,probe,ino,name);
}


/* ---------- TCP per-fd stream reassembly ---------- */
#define MAXFD 65536
struct stream { uint8_t *tx, *rx; uint32_t txn, rxn, txcap, rxcap; char peer[64]; int checked, member; };
static struct stream *fds[MAXFD];
static pthread_mutex_t fdmu = PTHREAD_MUTEX_INITIALIZER;
static int port_min=0, port_max=65535, ports_read=0;
static struct stream *getst(int fd){
    if (fd<0||fd>=MAXFD) return NULL;
    pthread_mutex_lock(&fdmu);
    struct stream *s=fds[fd];
    if(!s){ s=calloc(1,sizeof *s); strcpy(s->peer,"-"); fds[fd]=s; }
    if(!ports_read){ const char*a=getenv("RPCWIRE_PORT_MIN"),*b=getenv("RPCWIRE_PORT_MAX");
        if(a) port_min=atoi(a); if(b) port_max=atoi(b); ports_read=1; }
    pthread_mutex_unlock(&fdmu);
    if(!s->checked){
        struct sockaddr_storage ss; socklen_t sl=sizeof ss; s->member=0;
        /* a socket not connected yet is checked again on its next use */
        if(getpeername(fd,(struct sockaddr*)&ss,&sl)!=0){ if (errno!=ENOTCONN) s->checked=1; return NULL; }
        s->checked=1;
        if(ss.ss_family==AF_INET){
            struct sockaddr_in *in=(struct sockaddr_in*)&ss; int port=ntohs(in->sin_port);
            char ip[32]; inet_ntop(AF_INET,&in->sin_addr,ip,sizeof ip);
            snprintf(s->peer,sizeof s->peer,"%s:%d",ip,port);
            if(port>=port_min && port<=port_max) s->member=1;
        }
    }
    return s->member ? s : NULL;
}
static pthread_mutex_t stmu = PTHREAD_MUTEX_INITIALIZER;
static void feed(struct stream *s, int tx, const uint8_t *p, size_t n, int fd, uint64_t ns){
    pthread_mutex_lock(&stmu);
    uint8_t **b = tx? &s->tx : &s->rx; uint32_t *len = tx? &s->txn : &s->rxn; uint32_t *cap = tx? &s->txcap : &s->rxcap;
    if (*len + n > *cap){ uint32_t nc = (*len+(uint32_t)n)*2+64; uint8_t *nb=realloc(*b,nc); if(!nb){pthread_mutex_unlock(&stmu);return;} *b=nb; *cap=nc; }
    memcpy(*b+*len,p,n); *len += (uint32_t)n;
    uint32_t off=0;
    while (*len - off >= 4){
        uint32_t nlen = be32(*b+off);
        if (nlen==0 || nlen > 256u*1024*1024){ off=*len; break; } /* lost sync: drop */
        if (*len - off < 4 + nlen) break;
        emit(ns, tx?'S':'R', "tcp", (unsigned long long)fd, s->peer, *b+off, 4+nlen);
        off += 4 + nlen;
    }
    if (off){ memmove(*b,*b+off,*len-off); *len-=off; }
    pthread_mutex_unlock(&stmu);
}
static void feed_iov(struct stream *s, int tx, const struct iovec *iov, int cnt, size_t n, int fd, uint64_t ns){
    for (int i=0;i<cnt && n;i++){ size_t k = iov[i].iov_len < n ? iov[i].iov_len : n; feed(s,tx,iov[i].iov_base,k,fd,ns); n-=k; }
}

ssize_t writev(int fd, const struct iovec *iov, int cnt){
    static ssize_t (*r)(int,const struct iovec*,int); if(!r) r=dlsym(RTLD_NEXT,"writev");
    ssize_t n=r(fd,iov,cnt); uint64_t ns=now_ns();
    if(n>0){ struct stream *s=getst(fd); if(s) feed_iov(s,1,iov,cnt,(size_t)n,fd,ns); }
    return n;
}
ssize_t sendmsg(int fd, const struct msghdr *m, int flags){
    static ssize_t (*r)(int,const struct msghdr*,int); if(!r) r=dlsym(RTLD_NEXT,"sendmsg");
    ssize_t n=r(fd,m,flags); uint64_t ns=now_ns();
    if(n>0 && m){ struct stream *s=getst(fd); if(s) feed_iov(s,1,m->msg_iov,(int)m->msg_iovlen,(size_t)n,fd,ns); }
    return n;
}
ssize_t send(int fd, const void *b, size_t l, int flags){
    static ssize_t (*r)(int,const void*,size_t,int); if(!r) r=dlsym(RTLD_NEXT,"send");
    ssize_t n=r(fd,b,l,flags); uint64_t ns=now_ns();
    if(n>0){ struct stream *s=getst(fd); if(s) feed(s,1,b,(size_t)n,fd,ns); }
    return n;
}
ssize_t sendto(int fd, const void *b, size_t l, int flags, const struct sockaddr *a, socklen_t al){
    static ssize_t (*r)(int,const void*,size_t,int,const struct sockaddr*,socklen_t); if(!r) r=dlsym(RTLD_NEXT,"sendto");
    ssize_t n=r(fd,b,l,flags,a,al); uint64_t ns=now_ns();
    if(n>0 && !a){ struct stream *s=getst(fd); if(s) feed(s,1,b,(size_t)n,fd,ns); }
    return n;
}
ssize_t write(int fd, const void *b, size_t l){
    if(!real_write) real_write=dlsym(RTLD_NEXT,"write");
    ssize_t n=real_write(fd,b,l); uint64_t ns=now_ns();
    if(n>0 && fd!=logfd){ struct stream *s=getst(fd); if(s) feed(s,1,b,(size_t)n,fd,ns); }
    return n;
}
ssize_t recv(int fd, void *b, size_t l, int flags){
    static ssize_t (*r)(int,void*,size_t,int); if(!r) r=dlsym(RTLD_NEXT,"recv");
    ssize_t n=r(fd,b,l,flags); uint64_t ns=now_ns();
    if(n>0 && !(flags & MSG_PEEK)){ struct stream *s=getst(fd); if(s) feed(s,0,b,(size_t)n,fd,ns); }
    return n;
}
ssize_t read(int fd, void *b, size_t l){
    static ssize_t (*r)(int,void*,size_t); if(!r) r=dlsym(RTLD_NEXT,"read");
    ssize_t n=r(fd,b,l); uint64_t ns=now_ns();
    if(n>0){ struct stream *s=getst(fd); if(s) feed(s,0,b,(size_t)n,fd,ns); }
    return n;
}
ssize_t recvmsg(int fd, struct msghdr *m, int flags){
    static ssize_t (*r)(int,struct msghdr*,int); if(!r) r=dlsym(RTLD_NEXT,"recvmsg");
    ssize_t n=r(fd,m,flags); uint64_t ns=now_ns();
    if(n>0 && m && !(flags & MSG_PEEK)){ struct stream *s=getst(fd); if(s) feed_iov(s,0,m->msg_iov,(int)m->msg_iovlen,(size_t)n,fd,ns); }
    return n;
}
int close(int fd){
    static int (*r)(int); if(!r) r=dlsym(RTLD_NEXT,"close");
    if(fd>=0 && fd<MAXFD && fd!=logfd){ pthread_mutex_lock(&fdmu); struct stream *s=fds[fd]; fds[fd]=NULL; pthread_mutex_unlock(&fdmu);
        if(s){ free(s->tx); free(s->rx); free(s);} }
    return r(fd);
}

/* ---------- RDMA (libibverbs) ----------
 * ibv_post_send, ibv_post_recv and ibv_poll_cq are static inlines that call
 * through ctx->ops (infiniband/verbs.h), so the three ops slots are wrapped
 * when the exported ibv_create_qp() returns. Layout (rdma-core ABI, stable):
 *   struct ibv_context { device; ops; ... }, ops at offset 8.
 *   ops slots: poll_cq 11, post_send 25, post_recv 26.
 * Received frames are read from the buffer posted for that wr_id. */
struct ibv_sge_ { uint64_t addr; uint32_t length; uint32_t lkey; };
struct ibv_send_wr_ { uint64_t wr_id; struct ibv_send_wr_ *next; struct ibv_sge_ *sg_list; int num_sge; int opcode; };
struct ibv_recv_wr_ { uint64_t wr_id; struct ibv_recv_wr_ *next; struct ibv_sge_ *sg_list; int num_sge; };
struct ibv_wc_ { uint64_t wr_id; int status; int opcode; uint32_t vendor_err; uint32_t byte_len; uint32_t imm; uint32_t qp_num; };
enum { WR_SEND_=2, WR_SEND_WITH_IMM_=3, WC_RECV_BIT=1<<7 };
#define OPS_POLL_CQ 11
#define OPS_POST_SEND 25
#define OPS_POST_RECV 26

static void rdma_send_frame_(uint64_t ns, unsigned long long conn, struct ibv_send_wr_ *w){
    uint8_t tmp[32+5+8192]; uint32_t got=0;
    for (int s=0;s<w->num_sge && got<sizeof tmp;s++){ uint32_t k=w->sg_list[s].length; if(k>sizeof tmp-got) k=sizeof tmp-got;
        memcpy(tmp+got,(void*)(uintptr_t)w->sg_list[s].addr,k); got+=k; }
    if (got < 32+5 || memcmp(tmp,"EFSG",4) || tmp[5] != 1) return;
    uint32_t off = be32(tmp+20), total = be32(tmp+16);
    if (off != 0) return;
    uint32_t flen = total; if (flen > got-32) flen = got-32;
    emit(ns,'S',"rdma",conn,"-",tmp+32,flen);
}
static void rdma_recv_frame_(uint64_t ns, unsigned long long conn, const uint8_t *b, uint32_t len){
    if (len < 32+5 || memcmp(b,"EFSG",4) || b[5] != 1) return;
    uint32_t off = be32(b+20), total = be32(b+16);
    if (off != 0) return;
    uint32_t flen = total; if (flen > len-32) flen = len-32;
    emit(ns,'R',"rdma",conn,"-",b+32,flen);
}

#define RMAP 65536
static struct { uint64_t id; uint32_t qpn; uintptr_t addr; int used; } rmap[RMAP];
static pthread_mutex_t rmu = PTHREAD_MUTEX_INITIALIZER;
static uint32_t rhash(uint64_t id){ id ^= id>>33; id *= 0xff51afd7ed558ccdull; return (uint32_t)(id % RMAP); }
static void rmap_put(uint64_t id, uint32_t qpn, uintptr_t a){ pthread_mutex_lock(&rmu); uint32_t h=rhash(id ^ ((uint64_t)qpn<<40));
    for(uint32_t i=0;i<RMAP;i++){ uint32_t k=(h+i)%RMAP; if(!rmap[k].used || (rmap[k].id==id && rmap[k].qpn==qpn)){ rmap[k].used=1; rmap[k].id=id; rmap[k].qpn=qpn; rmap[k].addr=a; break; } }
    pthread_mutex_unlock(&rmu); }
static uintptr_t rmap_get(uint64_t id, uint32_t qpn){ uintptr_t a=0; pthread_mutex_lock(&rmu); uint32_t h=rhash(id ^ ((uint64_t)qpn<<40));
    for(uint32_t i=0;i<RMAP;i++){ uint32_t k=(h+i)%RMAP; if(!rmap[k].used) break; if(rmap[k].id==id && rmap[k].qpn==qpn){ a=rmap[k].addr; break; } }
    pthread_mutex_unlock(&rmu); return a; }

typedef int (*post_send_fn)(void*, struct ibv_send_wr_*, struct ibv_send_wr_**);
typedef int (*post_recv_fn)(void*, struct ibv_recv_wr_*, struct ibv_recv_wr_**);
typedef int (*poll_cq_fn)(void*, int, struct ibv_wc_*);
static post_send_fn real_post_send; static post_recv_fn real_post_recv; static poll_cq_fn real_poll_cq;

static int my_post_send(void *qp, struct ibv_send_wr_ *wr, struct ibv_send_wr_ **bad){
    uint64_t ns=now_ns();
    uint32_t qpn = *(uint32_t*)((char*)qp + 6*sizeof(void*) + 4);
    for (struct ibv_send_wr_ *w=wr; w; w=w->next)
        if ((w->opcode==WR_SEND_ || w->opcode==WR_SEND_WITH_IMM_) && w->num_sge>0 && w->sg_list)
            rdma_send_frame_(ns, qpn, w);
    return real_post_send(qp,wr,bad);
}
static int my_post_recv(void *qp, struct ibv_recv_wr_ *wr, struct ibv_recv_wr_ **bad){
    for (struct ibv_recv_wr_ *w=wr; w; w=w->next) if (w->num_sge>0 && w->sg_list) rmap_put(w->wr_id,*(uint32_t*)((char*)qp + 6*sizeof(void*) + 4),(uintptr_t)w->sg_list[0].addr);
    return real_post_recv(qp,wr,bad);
}
static int my_poll_cq(void *cq, int n, struct ibv_wc_ *wc){
    int k=real_poll_cq(cq,n,wc); uint64_t ns=now_ns();
    for (int i=0;i<k;i++){
        if (wc[i].status==0 && (wc[i].opcode & WC_RECV_BIT)){ uintptr_t a=rmap_get(wc[i].wr_id, wc[i].qp_num);
            uint8_t tmp[32+5+8192]; uint32_t len = wc[i].byte_len < sizeof tmp ? wc[i].byte_len : sizeof tmp;
            if(a && peek(tmp,a,len)) rdma_recv_frame_(ns, wc[i].qp_num, tmp, len); }
    }
    return k;
}
void *ibv_create_qp(void *pd, void *attr){
    static void *(*r)(void*,void*);
    if(!r){ /* v2: resolve the real symbol inside libibverbs itself (RTLD_NEXT returned a compat version that recursed). */
        void *h=dlopen("libibverbs.so.1", RTLD_LAZY|RTLD_NOLOAD);
        if(h) r=dlvsym(h,"ibv_create_qp","IBVERBS_1.1");
        if(!r) r=dlsym(RTLD_NEXT,"ibv_create_qp");
        if(r==(void*)ibv_create_qp) r=NULL;
    }
    static __thread int depth;
    if(!r || depth){ return r ? r(pd,attr) : NULL; }
    depth++;
    void *qp=r(pd,attr);
    depth--;
    if (qp){
        void *ctx=*(void**)qp; void **ops=(void**)((char*)ctx + sizeof(void*));
        static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
        pthread_mutex_lock(&m);
        if (ops[OPS_POST_SEND] && ops[OPS_POST_SEND] != (void*)my_post_send){
            real_post_send=(post_send_fn)ops[OPS_POST_SEND]; ops[OPS_POST_SEND]=(void*)my_post_send;
            real_post_recv=(post_recv_fn)ops[OPS_POST_RECV]; ops[OPS_POST_RECV]=(void*)my_post_recv;
            real_poll_cq=(poll_cq_fn)ops[OPS_POLL_CQ]; ops[OPS_POLL_CQ]=(void*)my_poll_cq;
            logline("%llu %d I rdma - - 0 0 -1 -1 -1 -1 wrapped_ops\n",(unsigned long long)now_ns(),(int)tid());
        }
        pthread_mutex_unlock(&m);
    }
    return qp;
}
