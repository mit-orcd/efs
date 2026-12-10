"""K289 temporary instrumentation, applied to a scratch devel (cfcb77d95) tree only, never committed to src: the client logs
each UNFORMED answer, the member logs its refusal (with group 0 applied/commit) and the moment it records formation.
Run from the tree root, build `make all tests/faults/efsd`, then `python3 scripts/evidence/k285/first_mount.py 200`
while `make -i test` loops beside it."""
from pathlib import Path
def sub(path, old, new):
    p=Path(path); s=p.read_text(); assert s.count(old)==1,old; p.write_text(s.replace(old,new))
sub('src/client/inode_rpc.c','''        struct efs_msg_raft_mkfs_reply reply;memcpy(&reply,payload,sizeof(reply));free(payload);
        if (efs_client_rpc_past_deadline()) return EFS_ERR_BUSY;
''','''        struct efs_msg_raft_mkfs_reply reply;memcpy(&reply,payload,sizeof(reply));free(payload);
        if (reply.rc==EFS_ERR_UNFORMED) {struct timespec p;clock_gettime(CLOCK_REALTIME,&p);fprintf(stderr,"K289PROBE client t=%ld.%03ld RAFT_MKFS cmd=%u sess_op=%u group=%u -> node %u rc=UNFORMED attempt=%u\\n",(long)p.tv_sec,p.tv_nsec/1000000,body[1],body[2],body[0],nid,attempt);}
        if (efs_client_rpc_past_deadline()) return EFS_ERR_BUSY;
''')
sub('src/server/raft_host.c','''        out->rc = EFS_ERR_UNFORMED;
        return;
    }
    /* A damaged metadata replica''','''        struct timespec p;clock_gettime(CLOCK_REALTIME,&p);
        pthread_mutex_lock(&h->mu);
        struct efs_raft *g0=group_raft(h,EFS_RAFT_GROUP_SHARD),*g2=group_raft(h,EFS_RAFT_GROUP_SHARD2);
        fprintf(stderr,"K289PROBE member t=%ld.%03ld node %u answers UNFORMED group=%u cmd=%u g0_applied=%llu g0_commit=%llu g2_attached=%d\\n",(long)p.tv_sec,p.tv_nsec/1000000,h->s->id,group,cmd[0],g0?(unsigned long long)efs_raft_applied(g0):0ULL,g0?(unsigned long long)efs_raft_commit(g0):0ULL,!!g2);
        pthread_mutex_unlock(&h->mu);
        out->rc = EFS_ERR_UNFORMED;
        return;
    }
    /* A damaged metadata replica''')
sub('src/server/raft_host.c','''    __atomic_store_n(&h->formed, 1, __ATOMIC_RELEASE);
    g2 = &h->g[1];''','''    __atomic_store_n(&h->formed, 1, __ATOMIC_RELEASE);
    {struct timespec p;clock_gettime(CLOCK_REALTIME,&p);fprintf(stderr,"K289PROBE member t=%ld.%03ld node %u recorded formation\\n",(long)p.tv_sec,p.tv_nsec/1000000,h->s->id);}
    g2 = &h->g[1];''')
# keep the probe lines of a failed start before the reproducer deletes the cluster
sub('scripts/evidence/k285/first_mount.py', "            failed += 1\n", """            failed += 1
            for f in sorted(c.dir.glob('*.log')):
                for line in f.read_text(errors='replace').splitlines():
                    if 'K289PROBE' in line or 'Could not establish' in line:
                        print(f.name, line[:300], flush=True)
""")
