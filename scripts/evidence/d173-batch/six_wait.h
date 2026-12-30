/* Timings in a separate diagnostic client. All counters are per benchmark
 * thread. Time in table_lock and forget_ino is included in stage_evict.
 * Do not add a nested counter to its enclosing operation. */
enum timer { STAGE, TABLE, FORGET, INDEX, ERASE, USER_LOOK, RENAME_RPC,
             UNLINK_RPC, MKDIR_RPC, REFRESH, NTIME };
static const char *timer_name[NTIME] = {"evict", "table", "forget", "idx", "erase",
        "lookup", "rename", "unlink", "create", "refresh"};
struct tally { uint64_t n,ns; };
static struct tally six_t[THREADS][NTIME];
static __thread struct tally *six_current;

static void add_time(enum timer t, uint64_t start)
{
    if (six_current) {
        six_current[t].n++;
        six_current[t].ns+=mono_ns()-start;
    }
}

#define MEASURE(type,tag,func,args,pass) \
    extern __typeof__(func) __real_##func; \
    extern __typeof__(func) __wrap_##func; \
    type __wrap_##func args { uint64_t at=mono_ns(); type rc=__real_##func pass; \
        add_time(tag,at); return rc; }
#define MEASURE_VOID(tag,func,args,pass) \
    extern __typeof__(func) __real_##func; \
    extern __typeof__(func) __wrap_##func; \
    void __wrap_##func args { uint64_t at=mono_ns(); __real_##func pass; add_time(tag,at); }

MEASURE_VOID(STAGE,efs_client_stage_evict_ino,(efs_ino_t i),(i))
MEASURE_VOID(TABLE,efs_client_table_lock,(void),())
MEASURE_VOID(FORGET,efs_export_forget_ino,(struct efs_export *e,efs_ino_t i),(e,i))
MEASURE(int,ERASE,efs_export_unlink_name_ex,
    (struct efs_export *e,efs_ino_t p,const char *n,int keep),(e,p,n,keep))
MEASURE(int,USER_LOOK,efs_client_rpc_lookup,
    (efs_export_id_t id,efs_ino_t p,const char *n,struct efs_inode *r),(id,p,n,r))
MEASURE(int,RENAME_RPC,efs_client_rpc_rename_at,
    (efs_export_id_t id,efs_ino_t p,const char *n,efs_ino_t q,const char *m,
     const struct efs_victim *v,struct efs_inode *r),(id,p,n,q,m,v,r))
MEASURE(int,UNLINK_RPC,efs_client_rpc_unlink,
    (efs_export_id_t id,efs_ino_t p,const char *n,int dir,const struct efs_victim *v),(id,p,n,dir,v))
MEASURE(int,MKDIR_RPC,efs_client_rpc_create,
    (efs_export_id_t id,efs_ino_t p,const char *n,uint32_t mode,uid_t u,gid_t g,
     uint32_t flags,efs_ino_t *i,struct efs_inode *r),(id,p,n,mode,u,g,flags,i,r))
MEASURE(int,REFRESH,efs_client_stat_refresh,(efs_ino_t i,struct efs_inode *r),(i,r))

extern __typeof__(pthread_mutex_lock) __real_pthread_mutex_lock;
int __wrap_pthread_mutex_lock(pthread_mutex_t *m)
{
    if (!six_current || m!=&g_client.idx_mu) return __real_pthread_mutex_lock(m);
    uint64_t start=mono_ns();
    int rc=__real_pthread_mutex_lock(m);
    add_time(INDEX,start);
    return rc;
}

static void timers(unsigned count)
{
    printf("waits %u %s",round_no,jobs[task]);
    for(int t=0;t<NTIME;t++) {
        uint64_t n=0,ns=0;
        for(int l=0;l<THREADS;l++) { n+=six_t[l][t].n; ns+=six_t[l][t].ns; }
        printf(" %s=%"PRIu64"/%.3f",timer_name[t],n,(double)ns/count/1e3);
    }
    putchar('\n');
}
