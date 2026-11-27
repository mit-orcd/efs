/* Appended to tests/test_raft.c transport fixture. The private core hooks are
 * real; ticket commands remain opaque fixture tags. Observe node 0 only, as a
 * daemon capture does, and do not mistake this for executing raft_host.c. */
#include "recorder.h"
#include <assert.h>
void pj_core_commit(int node,uint64_t boot,int group,uint64_t index,uint64_t term,const uint8_t *cmd,uint32_t len) {
    if(node)return;
    pthread_mutex_lock(&pj_mu);
    pj_emit("commit","\"node\":%d,\"boot\":%llu,\"group\":%d,\"index\":%llu,\"term\":%llu,\"tag\":%d",node,(unsigned long long)boot,group,(unsigned long long)index,(unsigned long long)term,len?cmd[0]:0);
    pthread_mutex_unlock(&pj_mu);
}
void pj_core_lifecycle(const char *kind,int node,uint64_t boot,int group,uint64_t commit,uint64_t applied,uint64_t snap) {
    if(node)return;
    pthread_mutex_lock(&pj_mu);
    pj_emit(kind,"\"node\":%d,\"boot\":%llu,\"group\":%d,\"commit\":%llu,\"applied\":%llu,\"snap\":%llu",node,(unsigned long long)boot,group,(unsigned long long)commit,(unsigned long long)applied,(unsigned long long)snap);
    pthread_mutex_unlock(&pj_mu);
}
int main(void) {
    struct net n={.n=3};struct efs_raft_store *st[3];struct efs_raft_cfg cfg={0};
    cfg.n=3;cfg.send=send_now;cfg.net=&n;
    for(int i=0;i<3;i++) {
        st[i]=efs_raft_mem_create();assert(st[i]);cfg.id=i;cfg.store=st[i];cfg.store_ctx=st[i];
        cfg.election_ticks=4+i*4;cfg.heartbeat_ticks=1;n.r[i]=test_raft_new(&cfg);assert(n.r[i]);
    }
    assert(elect(&n,20)==1);int leader=leader_id(&n);assert(leader==0);
    for(unsigned i=0;i<3;i++) {
        uint8_t cmd[2]={(uint8_t)(i==0?39:i==1?90:91),1};uint64_t index=0;
        uint64_t p=pj_boundary(0,0,leader,efs_raft_term(n.r[leader]),cmd[0]);
        int rc=efs_raft_propose(n.r[leader],cmd,sizeof(cmd),&index);
        pj_proposed(p,rc,index);assert(rc==EFS_OK);assert(elect(&n,2)==1);
    }
    /* No quorum: accepted locally, but no committed-entry event. */
    n.drop[1]=n.drop[2]=1;
    uint8_t cmd[2]={39,2};uint64_t index=0;
    uint64_t p=pj_boundary(0,0,leader,efs_raft_term(n.r[leader]),39);
    int rc=efs_raft_propose(n.r[leader],cmd,sizeof(cmd),&index);pj_proposed(p,rc,index);
    assert(rc==EFS_OK && efs_raft_commit(n.r[leader])<index);
    for(int i=0;i<3;i++){efs_raft_free(n.r[i]);efs_raft_mem_free(st[i]);}
    pj_dump(stdout);return failures!=0;
}
