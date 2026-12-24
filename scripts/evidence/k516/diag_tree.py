# K516 diagnosis only, never committed to src: diag_tree.py TREE adds a slow drive 0 (K516_SLOW_US, test build) and one
# line for each PUT over 1 s with its status, stream-begin and store times.
import sys
r=sys.argv[1]
def edit(f,a,b):
    p=r+'/'+f; s=open(p).read(); assert s.count(a)==1,(f,a,s.count(a)); open(p,'w').write(s.replace(a,b))
edit('src/server/writer.c','        efs_tls_path_hint = job->path_hint;\n','''        efs_tls_path_hint = job->path_hint;
#if EFS_FAULTS
        { const char *v = getenv("K516_SLOW_US"); /* diag, not committed: drive 0 only */
          const char *off = getenv("K516_NORMAL"); /* the drive is normal again once this file exists */
          if (v && job->path_index == 0 && (!off || access(off, F_OK))) usleep((useconds_t)atoi(v)); }
#endif
''')
f='src/server/put_upload.c'
edit(f,'int server_put_upload(struct efsd_server *s,','''#include <time.h>
static uint64_t efs_now_k516(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+(uint64_t)t.tv_nsec/1000000;}
int server_put_upload(struct efsd_server *s,''')
edit(f,'    uint32_t export_id=1,fi;\n    struct efs_put_ticket ticket;\n    int rc=efs_put_upload_header_decode','    uint64_t k0=efs_now_k516(),k1,k2;\n    uint32_t export_id=1,fi;\n    struct efs_put_ticket ticket;\n    int rc=efs_put_upload_header_decode')
edit(f,'memcpy(query+2,body+8,EFS_PUT_TICKET_WIRE_LEN);\n    struct efs_msg_raft_mkfs_reply authority;\n    server_raft_host_submit(query,sizeof(query),&authority);\n','memcpy(query+2,body+8,EFS_PUT_TICKET_WIRE_LEN);\n    struct efs_msg_raft_mkfs_reply authority;\n    server_raft_host_submit(query,sizeof(query),&authority);\n    k1=efs_now_k516();\n')
edit(f,'    if(rc!=EFS_OK)return rc;\n    pthread_mutex_lock(&s->lock);\n','    if(rc!=EFS_OK)return rc;\n    k2=efs_now_k516();\n    pthread_mutex_lock(&s->lock);\n')
edit(f,'    server_put_session_end(&guard);\n','''    server_put_session_end(&guard);
    { uint64_t k3=efs_now_k516();
      if(k3-k0>1000)fprintf(stderr,"k516diag put ci=%u fi=%u status_ms=%llu stream_ms=%llu store_ms=%llu path=%u\\n",
          ticket.ci,fi,(unsigned long long)(k1-k0),(unsigned long long)(k2-k1),(unsigned long long)(k3-k2),(unsigned)*path_used); }
''')
