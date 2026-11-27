/* Included only in a generated private raft_host.c; never in ordinary builds. */
#include "recorder.h"
_Static_assert(EFS_MD_CMD_PUT_TICKET_ADMIT==39,"update private tag contract");
struct pj_scope { uint64_t id, previous; struct efs_msg_raft_mkfs_reply *out; struct efs_raft_host *host; int group; };
static __thread uint64_t pj_current;
static void pj_scope_end(struct pj_scope *s) {
    if(s->id) {
        struct host_view v;host_view_get(&s->host->gv,s->group,&v);
        pthread_mutex_lock(&pj_mu);
        pj_emit("finish_view","\"arrival\":%llu,\"leader\":%d,\"term\":%llu",(unsigned long long)s->id,v.has && v.role==EFS_RAFT_LEADER?s->host->raft_id:-1,(unsigned long long)(v.has?v.term:0));
        pthread_mutex_unlock(&pj_mu);
    }
    if(s->id)pj_done(s->id,s->out->rc,s->out->salt,s->out->index);
    pj_current=s->previous;
}
static struct pj_scope pj_scope_start(struct efs_raft_host *h,int group,
                      const uint8_t *cmd,uint32_t len,struct efs_msg_raft_mkfs_reply *out) {
    struct pj_scope s={0,pj_current,out,h,group};
    if(!len || (cmd[0]!=EFS_MD_CMD_PUT_TICKET_ADMIT && cmd[0]!=EFS_MD_CMD_PUT_TICKET_ADMIT_BATCH))return s;
    struct efs_put_ticket t[32]; uint32_t n=1;
    int rc=cmd[0]==EFS_MD_CMD_PUT_TICKET_ADMIT?
        efs_put_ticket_decode(cmd+1,len-1,t):efs_put_ticket_batch_decode(cmd,len,t,&n);
    if(rc!=EFS_OK)n=0;
    struct host_view v; host_view_get(&h->gv,group,&v);
    int leader=v.has && v.role==EFS_RAFT_LEADER?h->raft_id:-1;
    s.id=pj_arrive(group,leader,v.has?v.term:0,cmd[0],n,efs_net_deadline_ms());
    pj_current=s.id;
    pthread_mutex_lock(&pj_mu);
    for(unsigned i=0;i<n;i++) {
        uint8_t wire[EFS_PUT_TICKET_WIRE_LEN],digest[32]; char hash[65];
        if(efs_put_ticket_encode(&t[i],wire)!=EFS_OK){pj_dropped++;continue;}
        efs_hash(wire,sizeof(wire),digest);
        for(unsigned j=0;j<32;j++)snprintf(hash+2*j,3,"%02x",digest[j]);
        char uuid[33]; for(unsigned j=0;j<16;j++)snprintf(uuid+2*j,3,"%02x",t[i].id.client_uuid[j]);
        pj_emit("ticket","\"arrival\":%llu,\"ordinal\":%u,\"session\":\"%s\",\"epoch\":%u,\"ticket_seq\":%llu,\"ino\":%llu,\"inode_gen\":%llu,\"ci\":%u,\"bytes\":%u,\"object\":%llu,\"hash\":\"%s\"",
            (unsigned long long)s.id,i,uuid,t[i].id.session_epoch,(unsigned long long)t[i].id.seq,
            (unsigned long long)t[i].ino,(unsigned long long)t[i].inode_gen,t[i].ci,2*t[i].fragment_len,(unsigned long long)t[i].object,hash);
    }
    pthread_mutex_unlock(&pj_mu); return s;
}

/* Raft's committed-entry read precedes config/no-op dispatch as well as host
 * apply. Thus the census includes internal kinds and retries, not just ADMIT. */
void pj_core_commit(int node, uint64_t boot, int group, uint64_t index,
                    uint64_t term, const uint8_t *cmd, uint32_t len) {
    uint8_t digest[32]; char hash[65]; efs_hash(cmd,len,digest);
    for(unsigned i=0;i<32;i++)snprintf(hash+2*i,3,"%02x",digest[i]);
    pthread_mutex_lock(&pj_mu);
    pj_emit("commit","\"node\":%d,\"boot\":%llu,\"group\":%d,\"index\":%llu,\"term\":%llu,\"tag\":%d,\"hash\":\"%s\"",node,(unsigned long long)boot,group,(unsigned long long)index,(unsigned long long)term,len?cmd[0]:0,hash);
    pthread_mutex_unlock(&pj_mu);
}

static void pj_wait_note(const char *state,int group,uint64_t index,const struct efs_apply_wait *w) {
    if(!pj_current)return;
    pthread_mutex_lock(&pj_mu);
    pj_emit("wait","\"arrival\":%llu,\"group\":%d,\"index\":%llu,\"state\":\"%s\",\"end_us\":%llu,\"cap_us\":%llu,\"extensions\":%u",(unsigned long long)pj_current,group,(unsigned long long)index,state,(unsigned long long)w->end_us,(unsigned long long)w->cap_us,w->extensions);
    pthread_mutex_unlock(&pj_mu);
}

void pj_core_lifecycle(const char *kind,int node,uint64_t boot,int group,
                      uint64_t commit,uint64_t applied,uint64_t snap) {
    pthread_mutex_lock(&pj_mu);
    pj_emit(kind,"\"node\":%d,\"boot\":%llu,\"group\":%d,\"commit\":%llu,\"applied\":%llu,\"snap\":%llu",node,(unsigned long long)boot,group,(unsigned long long)commit,(unsigned long long)applied,(unsigned long long)snap);
    pthread_mutex_unlock(&pj_mu);
}
