/* Real stripe_prove, fixture transport only. No product switches. */
#include <pthread.h>
#include <time.h>
#include <stdint.h>
#include <unistd.h>
#include <assert.h>
static unsigned created;
static uint64_t create_ns;
static uint64_t ns_now(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;
}
static int counted_create(pthread_t *t,const pthread_attr_t *a,void *(*fn)(void *),void *p) {
    uint64_t start=ns_now(); int rc=pthread_create(t,a,fn,p);
    __atomic_fetch_add(&create_ns,ns_now()-start,__ATOMIC_RELAXED);
    if(!rc)__atomic_fetch_add(&created,1,__ATOMIC_RELAXED);
    return rc;
}
static unsigned active[8], peak[8], delay_us;
static int deadline_mode, release_long;
static uint64_t short_deadline;
uint64_t efs_client_rpc_deadline_ms(void);
static int observe_recv(int id) {
    if(deadline_mode) {
        uint64_t d=efs_client_rpc_deadline_ms();
        if(d==short_deadline) {
            while(ns_now()/1000000<d)usleep(100);
            return 1;
        }
        while(!__atomic_load_n(&release_long,__ATOMIC_ACQUIRE))usleep(100);
    }
    unsigned a=__atomic_add_fetch(&active[id],1,__ATOMIC_RELAXED);
    unsigned old=__atomic_load_n(&peak[id],__ATOMIC_RELAXED);
    while(old<a && !__atomic_compare_exchange_n(&peak[id],&old,a,0,__ATOMIC_RELAXED,__ATOMIC_RELAXED)) {}
    if(delay_us)usleep(delay_us);
    __atomic_sub_fetch(&active[id],1,__ATOMIC_RELAXED);
    return 0;
}
#define EFS_COMMIT_TEST_RECV observe_recv
#define pthread_create counted_create
#define main original_fixture_main
#include "../../../tests/test_data_commit.c"
#undef main
#undef pthread_create

static void wait_sent(unsigned n) {
    uint64_t end=ns_now()+2000000000ull;
    for(int i=1;i<=3;i++)while((unsigned)__atomic_load_n(&commits[i],__ATOMIC_ACQUIRE)<n) {
        assert(ns_now()<end);usleep(100);
    }
}
static void arrival(void) {
    assert(put(80,0,1,2,3,7)==EFS_OK);
    for(int i=1;i<=3;i++)hold[i]=1;
    struct fsync_thread a={.ino=80};
    assert(!pthread_create(&a.t,NULL,do_fsync,&a));wait_sent(1);
    assert(put(80,1,1,2,3,7)==EFS_OK);
    for(int i=1;i<=3;i++)__atomic_store_n(&hold[i],0,__ATOMIC_RELEASE);
    pthread_join(a.t,NULL);assert(a.rc==EFS_OK && live()==1);
    reset();assert(efs_client_data_commit(80)==EFS_OK && !live());
    for(int i=1;i<=3;i++)assert(commits[i]==1);
    puts("arrival: PASS late acknowledgements require new COMMITs");
}
static void failures(void) {
    assert(put(81,0,1,2,3,7)==EFS_OK);
    epochs[1]++;epochs[2]++;mark_rc=EFS_ERR_IO;
    assert(efs_client_data_commit(81)==EFS_ERR_IO && live()==1);
    epochs[1]--;epochs[2]--; /* LOST remains LOST; later old-verifier reply cannot heal it. */
    assert(efs_client_data_commit(81)==EFS_ERR_IO && live()==1);
    puts("incarnation: PASS mismatched verifier stays failed");
}
static void failed_replies(void) {
    assert(put(84,0,1,2,3,7)==EFS_OK);
    fail_io[1]=fail_io[2]=1;
    assert(efs_client_data_commit(84)==EFS_ERR_IO && live()==1);
    heal();assert(efs_client_data_commit(84)==EFS_OK && !live());
    assert(put(85,0,1,2,3,7)==EFS_OK);
    bad_len[1]=bad_len[2]=1;
    assert(efs_client_data_commit(85)==EFS_ERR_IO && live()==1);
    heal();assert(efs_client_data_commit(85)==EFS_OK && !live());
    puts("replies: PASS barrier errors and malformed replies retain obligations");
}
struct deadline_caller { efs_ino_t ino; uint64_t budget; int rc; };
static void *deadline_call(void *v) {
    struct deadline_caller *c=v;deadline=c->budget;
    c->rc=efs_client_data_commit(c->ino);assert(deadline==c->budget);return NULL;
}
static void independent(void) {
    assert(put(82,0,1,2,3,7)==EFS_OK);
    assert(put(83,0,1,2,3,7)==EFS_OK);
    deadline_mode=1;short_deadline=mono_ms()+50;
    struct deadline_caller a={82,short_deadline,0},b={83,mono_ms()+2000,0};
    pthread_t at,bt;assert(!pthread_create(&bt,NULL,deadline_call,&b));
    assert(!pthread_create(&at,NULL,deadline_call,&a));
    pthread_join(at,NULL);assert(a.rc==EFS_ERR_IO && live()==2);
    __atomic_store_n(&release_long,1,__ATOMIC_RELEASE);pthread_join(bt,NULL);
    assert(b.rc==EFS_OK && live()==1);
    deadline_mode=0;assert(efs_client_data_commit(82)==EFS_OK && !live());
    puts("deadlines: PASS short caller fails independently; long caller succeeds; TLS restored");
}
static void bench(unsigned concurrency) {
    enum { ROUNDS=100 }; uint64_t samples[ROUNDS*8];unsigned total=0;
    uint64_t begin=ns_now();
    for(unsigned r=0;r<ROUNDS;r++) {
        struct fsync_thread f[8]={0};
        for(unsigned i=0;i<concurrency;i++) {
            f[i].ino=100+i;assert(put(f[i].ino,0,1,2,3,7)==EFS_OK);
        }
        uint64_t start=ns_now();
        for(unsigned i=0;i<concurrency;i++)assert(!pthread_create(&f[i].t,NULL,do_fsync,&f[i]));
        for(unsigned i=0;i<concurrency;i++){pthread_join(f[i].t,NULL);assert(f[i].rc==EFS_OK);}
        samples[total++]=ns_now()-start;assert(!live());
    }
    for(unsigned i=0;i<total;i++)for(unsigned j=i+1;j<total;j++)if(samples[j]<samples[i]){uint64_t t=samples[i];samples[i]=samples[j];samples[j]=t;}
    printf("concurrency=%u delay_us=%u fsyncs=%u workers=%u rpc=%d peak_node_rpc=%u create_call_us=%.3f wave_p50_us=%.3f wave_p95_us=%.3f wave_p99_us=%.3f elapsed_ms=%.3f\n",
       concurrency,delay_us,ROUNDS*concurrency,created,commits[1]+commits[2]+commits[3],peak[1],
       create_ns/1000.0/created,samples[total/2]/1000.,samples[total*95/100]/1000.,samples[total*99/100]/1000.,(ns_now()-begin)/1e6);
}
int main(int argc,char **argv) {
    for(int i=1;i<NN;i++)epochs[i]=101;
    if(argc==2 && !strcmp(argv[1],"arrival")){arrival();return 0;}
    if(argc==2 && !strcmp(argv[1],"incarnation")){failures();return 0;}
    if(argc==2 && !strcmp(argv[1],"replies")){failed_replies();return 0;}
    if(argc==2 && !strcmp(argv[1],"deadlines")){independent();return 0;}
    assert(argc==3);unsigned c=(unsigned)atoi(argv[1]);assert(c>=1 && c<=8);
    delay_us=(unsigned)atoi(argv[2]);assert(delay_us<=10000);bench(c);return 0;
}
