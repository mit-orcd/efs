/* D173 measurement only. Build twice, see six.mk. Share exactly the
 * efs-bench startup, empty-file helper and production RPC implementations. */
#include <stdint.h>
struct counters { uint64_t calls, checkout, send, recv, backoff, busy; };
void six_snapshot(struct counters *);
#ifdef SIX_COUNTERS
#include "../../../src/client/inode_rpc.c"
void six_snapshot(struct counters *out)
{
#define LOAD(x) __atomic_load_n(&efs_rpc_##x, __ATOMIC_RELAXED)
    *out = (struct counters){LOAD(calls), LOAD(checkout_us), LOAD(send_us),
                             LOAD(recv_us), LOAD(busy_us), LOAD(busy_n)};
#undef LOAD
}
#else
#define main original_bench_main
#include "../../../src/client/efs_bench.c"
#undef main
#include <inttypes.h>

enum { THREADS=32, POINTS=65536, PARENTS=10000, MAX_MUT=4096, CAP=1000 };
enum job { DIRS, LOOK, ATTR, LIST, LANES, FILES, MOVE, MOVED, DROP, GONE, MK, MADE };
static const char *jobs[] = {"parents","lookup","getattr","readdir","lanes","files",
                              "rename","moved","unlink","gone","mkdir","made"};
static efs_ino_t parents[PARENTS], inodes[POINTS], lanes[THREADS], leaves[MAX_MUT], dirs[MAX_MUT];
static uint64_t times_ns[POINTS], counts[THREADS], pages[THREADS];
static unsigned nwork, ready, go, failures, round_no;
static enum job task;
static char prefix[49];
static FILE *phases;
static int mkdir_pairs;
static uint64_t lane_end[THREADS];
#ifdef SIX_WAITS
#include "six_wait.h"
#endif

static uint64_t six_wall(void)
{
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static int list_one(unsigned i, unsigned lane)
{
    unsigned slot = (i*7919u + 197u*round_no) % PARENTS;
    uint32_t source=0, done=0;
    char cursor[EFS_MAX_NAME]="";
    unsigned char seen[CAP]={0};
    unsigned total=0, requests=0;
    while (!done) {
        struct efs_inode rows[EFS_READDIR_MAX];
        uint32_t n=EFS_READDIR_MAX;
        if (++requests>4096) return -1;
        int rc=efs_client_rpc_readdir_cur(g_client.export_id,parents[slot],rows,&n,
                                          &source,cursor,&done);
        if (rc || n>EFS_READDIR_MAX) return rc ? rc : -2;
        for (unsigned j=0;j<n;j++) {
            char *s=rows[j].name;
            if (s[0]!='f' || s[13]) return -3;
            uint64_t id=0;
            for (int k=1;k<=12;k++) {
                if(s[k]<'0'||s[k]>'9') return -4;
                id=id*10+s[k]-'0';
            }
            uint64_t off=id-(1000000u+slot*CAP);
            if (off>=CAP || seen[off]++) return -5;
            total++;
        }
    }
    pages[lane]+=requests;
    return total==CAP ? 0 : -6;
}

static int one(unsigned i, unsigned lane)
{
    struct efs_inode row;
    char a[96], b[32];
    efs_ino_t parent=lanes[lane];
    int rc;
    if (task==DIRS) {
        snprintf(a,sizeof(a),"/fill-1000-%u",1000u+i);
        rc=efs_client_lookup(a,&row);
        if (rc || !row.ino || !S_ISDIR(row.mode)) return -7;
        parents[i]=row.ino;
        return 0;
    }
    if (task==LOOK) {
        /* Rotate a full 2^16 permutation through the ten million original files. */
        uint32_t slot=(i*40503u+round_no*12289u)%POINTS;
        uint32_t id=1000000+(uint64_t)slot*10000000/POINTS;
        snprintf(a,sizeof(a),"f%012u",id);
        parent=parents[(id-1000000)/CAP];
        rc=efs_client_rpc_lookup(g_client.export_id,parent,a,&row);
        if (rc || !row.ino || !S_ISREG(row.mode) || row.parent!=parent ||
            strncmp(row.name,a,sizeof(row.name))) return rc ? rc : -8;
        inodes[i]=row.ino;
        return 0;
    }
    if (task==ATTR) {
        /* Different order to avoid immediately requesting the last hot inodes. */
        efs_ino_t ino=inodes[(i*31847u)%nwork];
        rc=efs_client_rpc_getattr(g_client.export_id,ino,&row);
        return rc ? rc : (ino && row.ino==ino && S_ISREG(row.mode) ? 0 : -9);
    }
    if (task==LIST) return list_one(i,lane);
    if (task==LANES) {
        snprintf(a,sizeof(a),"six-%s-r%u-l%u",prefix,round_no,lane);
        if (efs_client_rpc_lookup(g_client.export_id,EFS_ROOT_INO,a,&row)!=EFS_ERR_NOT_FOUND)
            return -10; /* never reuse an existing parent */
        lanes[lane]=efs_client_create(EFS_ROOT_INO,a,S_IFDIR|0755,0,0);
        return lanes[lane] ? 0 : -11;
    }
    if (!parent) return -12;
    snprintf(a,sizeof(a),"a%06u",i);
    snprintf(b,sizeof(b),"b%06u",i);
    if (task==FILES) return bench_create_empty(parent,a,&leaves[i]);
    if (task==MOVE) return efs_client_rename_at(leaves[i],parent,a,parent,b);
    if (task==MOVED || task==GONE) {
        if (efs_client_rpc_lookup(g_client.export_id,parent,a,&row)!=EFS_ERR_NOT_FOUND) return -13;
        rc=efs_client_rpc_lookup(g_client.export_id,parent,b,&row);
        if (task==GONE) return rc==EFS_ERR_NOT_FOUND ? 0 : -14;
        return !rc && row.ino==leaves[i] && S_ISREG(row.mode) ? 0 : -15;
    }
    /* This phase is reachable only after every MOVED check succeeded. */
    if (task==DROP) return efs_client_unlink(parent,b,false);
    snprintf(a,sizeof(a),"d%06u",i);
    if (task==MK) {
        dirs[i]=efs_client_create(parent,a,S_IFDIR|0755,0,0);
        return dirs[i] ? 0 : -16;
    }
    rc=efs_client_rpc_lookup(g_client.export_id,parent,a,&row);
    return !rc && row.ino==dirs[i] && S_ISDIR(row.mode) ? 0 : -17;
}

static pthread_mutex_t start_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t start_cv=PTHREAD_COND_INITIALIZER;
static void *worker(void *arg)
{
    unsigned lane=(uintptr_t)arg;
#ifdef SIX_WAITS
    six_current=six_t[lane];
    memset(six_current,0,sizeof six_t[lane]);
#endif
    pthread_mutex_lock(&start_mu);
    ready++;
    pthread_cond_broadcast(&start_cv);
    while(!go) pthread_cond_wait(&start_cv,&start_mu);
    pthread_mutex_unlock(&start_mu);
    for(unsigned i=lane;i<nwork;i+=THREADS) {
        if (__atomic_load_n(&failures,__ATOMIC_RELAXED)) break;
        uint64_t before=mono_ns();
        int rc=one(i,lane);
        times_ns[i]=mono_ns()-before;
        if (rc) {
            if (!__atomic_fetch_add(&failures,1,__ATOMIC_RELAXED))
                fprintf(stderr,"failed round=%u job=%s item=%u rc=%d\n",round_no,jobs[task],i,rc);
            break;
        }
        counts[lane]++;
    }
    if (mkdir_pairs && task==MK) lane_end[lane]=mono_ns();
    return NULL;
}

static int phase(enum job op,unsigned count,int measure)
{
    struct counters before,after;
    pthread_t t[THREADS];
    memset(counts,0,sizeof counts);
    memset(pages,0,sizeof pages);
    task=op; nwork=count;
    ready=go=failures=0;
    unsigned launched=0;
    for(;launched<THREADS;launched++)
        if (pthread_create(&t[launched],NULL,worker,(void *)(uintptr_t)launched)) break;
    pthread_mutex_lock(&start_mu);
    while (ready<launched) pthread_cond_wait(&start_cv,&start_mu);
    if (launched<THREADS) __atomic_store_n(&failures,1,__ATOMIC_RELAXED);
    six_snapshot(&before);
    uint64_t wall=six_wall(),start=mono_ns();
    go=1;
    pthread_cond_broadcast(&start_cv);
    pthread_mutex_unlock(&start_mu);
    for(unsigned i=0;i<launched;i++) pthread_join(t[i],NULL);
    uint64_t elapsed=mono_ns()-start,finish=six_wall();
    six_snapshot(&after);
    uint64_t ok=0,np=0,sum=0;
    for(unsigned i=0;i<THREADS;i++){ok+=counts[i];np+=pages[i];}
    if (failures || ok!=count || !elapsed) return 1;
    if (!measure) return 0;
    if (mkdir_pairs && op==MK) {
        for (unsigned lane=0;lane<THREADS;lane++) {
            uint64_t ns=0, slow=0;
            for (unsigned j=lane;j<count;j+=THREADS) {
                ns+=times_ns[j];
                if (slow<times_ns[j]) slow=times_ns[j];
            }
            printf("lane %u %u %"PRIu64" %"PRIu64" %"PRIu64"\n",
                   round_no,lane,lane_end[lane]-start,ns,slow);
        }
    }
#ifdef SIX_WAITS
    timers(count);
#endif
    bench_lat_sort(times_ns,count);
    for(unsigned i=0;i<count;i++) sum+=times_ns[i];
    if (fprintf(phases,"r%u-%s\t%"PRIu64"\t%"PRIu64"\n",round_no,jobs[op],wall,finish)<0 ||
        fflush(phases)) return 1;
    printf("six %u %s %u %"PRIu64" %"PRIu64" %"PRIu64" %"PRIu64" %"PRIu64" %"PRIu64" %"PRIu64
           " %"PRIu64" %"PRIu64" %"PRIu64" %"PRIu64" %"PRIu64" %"PRIu64"\n",
           round_no,jobs[op],count,elapsed,sum,bench_pct(times_ns,count,500),
           bench_pct(times_ns,count,950),bench_pct(times_ns,count,990),times_ns[count-1],np,
           after.calls-before.calls,after.checkout-before.checkout,after.send-before.send,
           after.recv-before.recv,after.backoff-before.backoff,after.busy-before.busy);
    return fflush(stdout)!=0;
}

static int run_six(int profile)
{
    if (phase(DIRS,PARENTS,0)) return 1;
    for(round_no=0;round_no<=(profile?1u:5u);round_no++) {
        unsigned writes=!round_no ? 128 : profile ? MAX_MUT : 2048;
        unsigned points=round_no ? POINTS : 4096;
        unsigned lists=!round_no ? 32 : profile ? 512 : 128;
        if (phase(LOOK,points,1)||phase(ATTR,points,1)||phase(LIST,lists,1)||
            phase(LANES,THREADS,0)||phase(FILES,writes,0)||phase(MOVE,writes,1)||
            phase(MOVED,writes,0)||phase(DROP,writes,1)||phase(GONE,writes,0)||
            phase(MK,writes,1)||phase(MADE,writes,0)) return 1;
        printf("verified %u\n",round_no);
    }
    return 0;
}

/* Separate diagnostic. Each pair uses two fresh sets of empty parents.
 * Keep the original six-operation trial and its timings independent. */
static int run_mkdir_pairs(void)
{
    for (unsigned pair=0;pair<=5;pair++) {
        unsigned n=pair ? 2048 : 128;
        round_no=2*pair;
        /* Give previous cleanup a chance to drain. Check actual overlap
         * against the member logs, as the pause alone cannot guarantee it. */
        sleep(3);
        if (phase(LANES,THREADS,0)||phase(MK,n,1)||phase(MADE,n,0)) return 1;
        round_no++;
        if (phase(LANES,THREADS,0)||phase(FILES,n,0)||phase(MOVE,n,0)||
            phase(MOVED,n,0)||phase(DROP,n,1)||phase(GONE,n,0)||
            phase(MK,n,1)||phase(MADE,n,0)) return 1;
        printf("verified pair %u\n",pair);
    }
    return 0;
}

int main(int argc,char **argv)
{
    if(argc!=5 || strlen(argv[2])<5 || strlen(argv[2])>=sizeof(prefix) ||
        strspn(argv[2],"abcdefghijklmnopqrstuvwxyz0123456789-")!=strlen(argv[2]) ||
        (strcmp(argv[3],"baseline") && strcmp(argv[3],"profile") &&
         strcmp(argv[3],"mkdir"))) return 2;
    strcpy(prefix,argv[2]);
    phases=fopen(argv[4],"wx");
    if(!phases) return 2;
    setlinebuf(stdout);
    if(published_client_start(argv[1],"default",0)!=EFS_OK) return 1;
    mkdir_pairs=!strcmp(argv[3],"mkdir");
    int rc=mkdir_pairs ? run_mkdir_pairs() : run_six(!strcmp(argv[3],"profile"));
    if(efs_client_shutdown()!=EFS_OK || fclose(phases)) return 1;
    return rc;
}
#endif
