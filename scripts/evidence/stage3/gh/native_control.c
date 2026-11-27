/* Native observer control, not a daemon/workload or protocol correctness test. */
#include "stage3_h.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <unistd.h>
#include <time.h>
struct request { uint64_t ino,phase; };
static int fd;
static unsigned char uuid[16]={1};
static void transfer(int socket,void *data,size_t len,int sending)
{
    unsigned char *p=data;
    while(len){ssize_t n=sending?write(socket,p,len):read(socket,p,len);assert(n>0);p+=n;len-=(size_t)n;}
}
static void request(uint64_t ino,unsigned phase)
{
    struct request r={ino,phase};unsigned char response;
    uint64_t id=ghh_send(fd,42,&r,sizeof(r),NULL,0);
    transfer(fd,&r,sizeof(r),1);ghh_sent(id,0);
    uint64_t w=ghh_reply_wait(fd);transfer(fd,&response,1,0);ghh_waited(w,0);assert(response==0);
}
static uint64_t file_bind(uint64_t ino)
{return ghh_file(1,ino,7,uuid,2,ino);}
static void *background(void *unused)
{(void)unused;ghh_entry(4,0,900,1,77,0);ghh_entry(5,0,900,1,77,0);return NULL;}
static void server(const char *portfile)
{
    int listener=socket(AF_INET,SOCK_STREAM,0);assert(listener>=0);
    struct sockaddr_in a={0};a.sin_family=AF_INET;a.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
    assert(!bind(listener,(struct sockaddr*)&a,sizeof(a)));
    socklen_t len=sizeof(a);assert(!getsockname(listener,(struct sockaddr*)&a,&len));assert(!listen(listener,1));
    FILE *f=fopen(portfile,"w");assert(f);fprintf(f,"%u\n",ntohs(a.sin_port));fclose(f);
    fd=accept(listener,NULL,NULL);assert(fd>=0);
    ghh_entry(12,0,901,0,26,0); /* retained completion, not a term-bearing proposal */
    for(unsigned i=0;i<14;i++) {
        struct request r;transfer(fd,&r,sizeof(r),0);
        GHH_AUTO(s,ghh_receive(fd,42,&r,sizeof(r)));
        pthread_t t;assert(!pthread_create(&t,NULL,background,NULL));assert(!pthread_join(t,NULL));
        if(r.phase!=GHH_PUT) {
            unsigned tag=r.phase==GHH_ADMIT?39:r.phase==GHH_SETTLE?91:(unsigned)r.phase;
            ghh_entry(4,1,r.ino*10+r.phase,3,tag,0);
            ghh_entry(5,1,r.ino*10+r.phase,3,tag,0);
            ghh_entry(5,1,r.ino*10+r.phase,3,tag,0); /* repeat committed callback */
        }
        unsigned char response=0;transfer(fd,&response,1,1);
    }
    close(fd);close(listener);
}
struct job {uint64_t ino,parent;pthread_mutex_t mu;pthread_cond_t cv;int done;};
static void *worker(void *arg)
{
    struct job *j=arg;struct ghh_scope job=ghh_begin(GHH_JOB,j->ino,j->ino==2?0:j->parent);
    if(j->ino==2)ghh_dependency(j->parent);
    struct ghh_scope admit=ghh_begin(GHH_ADMIT,j->ino,0);uint64_t b=file_bind(j->ino);
    request(j->ino,GHH_ADMIT);ghh_outcome(b,GHH_ADMIT,1,0);ghh_end(&admit,0);
    struct ghh_scope put=ghh_begin(GHH_PUT,j->ino,0);b=file_bind(j->ino);
    request(j->ino,GHH_PUT);request(j->ino,GHH_PUT);ghh_outcome(b,GHH_PUT,1,0);ghh_end(&put,0);
    ghh_end(&job,0);
    pthread_mutex_lock(&j->mu);j->done=1;pthread_cond_signal(&j->cv);pthread_mutex_unlock(&j->mu);return NULL;
}
static void *settler(void *arg)
{
    uint64_t ino=*(uint64_t*)arg;
    struct ghh_scope s=ghh_begin(GHH_SETTLE,ino,0);uint64_t b=file_bind(ino);
    request(ino,GHH_SETTLE);ghh_outcome(b,GHH_SETTLE,1,0);ghh_end(&s,0);return NULL;
}
struct pub_job {uint64_t ino,owner;pthread_mutex_t mu;pthread_cond_t cv;int ready,go,done;};
static void *publisher(void *arg)
{
    struct pub_job *j=arg;struct ghh_scope bg=ghh_begin(GHH_BACKGROUND_PUBLISH,j->ino,0);
    pthread_mutex_lock(&j->mu);j->owner=bg.id;j->ready=1;pthread_cond_broadcast(&j->cv);
    while(!j->go)pthread_cond_wait(&j->cv,&j->mu);
    pthread_mutex_unlock(&j->mu);
    struct ghh_scope publish=ghh_begin(GHH_PUBLISH,j->ino,0);
    uint64_t b=ghh_file(1,j->ino,7,NULL,0,j->ino);
    request(j->ino,GHH_PUBLISH);ghh_outcome(b,GHH_PUBLISH,1,0);ghh_end(&publish,0);ghh_end(&bg,0);
    pthread_mutex_lock(&j->mu);j->done=1;pthread_cond_broadcast(&j->cv);pthread_mutex_unlock(&j->mu);return NULL;
}
static void client(unsigned port)
{
    fd=socket(AF_INET,SOCK_STREAM,0);assert(fd>=0);
    struct sockaddr_in a={0};a.sin_family=AF_INET;a.sin_addr.s_addr=htonl(INADDR_LOOPBACK);a.sin_port=htons((uint16_t)port);
    assert(!connect(fd,(struct sockaddr*)&a,sizeof(a)));
    for(uint64_t ino=1;ino<=2;ino++) {
        struct ghh_scope create=ghh_begin(GHH_CREATE,0,0);
        request(ino,GHH_CREATE);ghh_file(1,ino,7,uuid,2,100+ino);ghh_end(&create,0);
        struct ghh_scope write_scope=ghh_begin(GHH_WRITE,ino,0);
        struct ghh_scope enqueue=ghh_begin(GHH_ENQUEUE,ino,0);
        struct job j={ino,enqueue.id,PTHREAD_MUTEX_INITIALIZER,PTHREAD_COND_INITIALIZER,0};
        pthread_t t;pthread_mutex_lock(&j.mu);assert(!pthread_create(&t,NULL,worker,&j));
        while(!j.done)assert(!ghh_cond_wait(&j.cv,&j.mu,enqueue.id));
        pthread_mutex_unlock(&j.mu);assert(!pthread_join(t,NULL));pthread_cond_destroy(&j.cv);pthread_mutex_destroy(&j.mu);
        ghh_end(&enqueue,0);ghh_end(&write_scope,1); /* write returns bytes */
        struct ghh_scope fsync=ghh_begin(GHH_FSYNC,ino,0);
        if(ino==2) {
            struct pub_job j={ino,0,PTHREAD_MUTEX_INITIALIZER,PTHREAD_COND_INITIALIZER,0,0,0};pthread_t t;
            pthread_mutex_lock(&j.mu);assert(!pthread_create(&t,NULL,publisher,&j));
            while(!j.ready)pthread_cond_wait(&j.cv,&j.mu);
            struct ghh_scope publish=ghh_begin(GHH_PUBLISH,ino,0);
            ghh_depends_on(j.owner);j.go=1;pthread_cond_broadcast(&j.cv);
            while(!j.done){struct timespec until;clock_gettime(CLOCK_REALTIME,&until);until.tv_sec+=5;
                uint64_t w=ghh_wait(3,ghh_current());int rc=pthread_cond_timedwait(&j.cv,&j.mu,&until);ghh_waited(w,rc);assert(!rc);}
            pthread_mutex_unlock(&j.mu);assert(!pthread_join(t,NULL));ghh_end(&publish,0);
            pthread_cond_destroy(&j.cv);pthread_mutex_destroy(&j.mu);
        } else {
            struct ghh_scope publish=ghh_begin(GHH_PUBLISH,ino,0);
            uint64_t b=ghh_file(1,ino,7,NULL,0,ino);
            request(ino,GHH_PUBLISH);ghh_outcome(b,GHH_PUBLISH,1,0);ghh_end(&publish,0);
        }
        ghh_end(&fsync,0);
        struct ghh_scope close_scope=ghh_begin(GHH_CLOSE,ino,0);request(ino,GHH_CLOSE);ghh_end(&close_scope,0);
        assert(!pthread_create(&t,NULL,settler,&ino));assert(!pthread_join(t,NULL));
    }
    close(fd);
}
int main(int argc,char **argv)
{
    assert(argc==3);
    if(!strcmp(argv[1],"joberror")){int result=-5;GHH_AUTO(s,ghh_begin(GHH_JOB,1,0));s.result=&result;return 0;}
    if(!strcmp(argv[1],"idlewait")){for(unsigned i=0;i<10000;i++)ghh_waited(ghh_wait(1,0),0);return 0;}
    if(!strcmp(argv[1],"multisocket")){
        int listener=socket(AF_INET,SOCK_STREAM,0);assert(listener>=0);
        struct sockaddr_in a={0};a.sin_family=AF_INET;a.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
        assert(!bind(listener,(struct sockaddr*)&a,sizeof(a)));socklen_t len=sizeof(a);
        assert(!getsockname(listener,(struct sockaddr*)&a,&len));assert(!listen(listener,2));
        int tx[2],rx[2];uint64_t ids[2];
        GHH_AUTO(scope,ghh_begin(GHH_WRITE,1,0));
        for(unsigned i=0;i<2;i++){
            tx[i]=socket(AF_INET,SOCK_STREAM,0);assert(tx[i]>=0);assert(!connect(tx[i],(struct sockaddr*)&a,sizeof(a)));
            rx[i]=accept(listener,NULL,NULL);assert(rx[i]>=0);
            assert(!ghh_reply_wait(tx[i])); /* declaration: no pending request */
            ids[i]=ghh_send(tx[i],42,NULL,0,NULL,0);ghh_sent(ids[i],0);
        }
        for(unsigned i=0;i<2;i++){
            uint64_t w=ghh_reply_wait(tx[i]);assert(w);ghh_waited(w,0);
            assert(!ghh_reply_wait(tx[i]));close(tx[i]);close(rx[i]);
        }
        close(listener);return 0;
    }
    if(!strcmp(argv[1],"overlap")){
        int listener=socket(AF_INET,SOCK_STREAM,0);assert(listener>=0);
        struct sockaddr_in a={0};a.sin_family=AF_INET;a.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
        assert(!bind(listener,(struct sockaddr*)&a,sizeof(a)));socklen_t len=sizeof(a);
        assert(!getsockname(listener,(struct sockaddr*)&a,&len));assert(!listen(listener,1));
        int sender=socket(AF_INET,SOCK_STREAM,0);assert(sender>=0);assert(!connect(sender,(struct sockaddr*)&a,sizeof(a)));
        int receiver=accept(listener,NULL,NULL);assert(receiver>=0);
        uint64_t first=ghh_send(sender,42,NULL,0,NULL,0),second=ghh_send(sender,42,NULL,0,NULL,0);
        ghh_sent(second,0);ghh_sent(first,0);close(sender);close(receiver);close(listener);return 0;
    }
    if(!strcmp(argv[1],"overflow")){for(unsigned i=0;i<1000;i++)ghh_entry(5,1,i+1,1,1,0);return 0;}
    if(!strcmp(argv[1],"server"))server(argv[2]);else client((unsigned)strtoul(argv[2],NULL,10));
    return 0;
}
