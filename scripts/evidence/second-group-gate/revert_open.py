p='src/client/efs_fuse/delegation.c'; s=open(p).read()
def sub(a,b):
    global s; assert s.count(a)==1,a; s=s.replace(a,b)
# the open() hunks of 23341918c, reversed; the stat() and session-wait parts stay
sub("    p->retry_at = 0; /* K472: look once now; a later SIGKILL sends no second interrupt, so it then looks on a timer */\n","")
sub("woken = stopping || (p->busy && p->releases","woken = stopping || p->interrupted || (p->busy && p->releases")
sub("int interrupted = !stop && fuse_req_killed(p->req);\n        int rc = stop || interrupted ? EFS_ERR_NO_QUORUM : open_step","int interrupted = !stop && fuse_req_interrupted(p->req);\n        int rc = stop || interrupted ? EFS_ERR_NO_QUORUM : open_step")
sub("""            pthread_mutex_lock(&mu);
            /* A held transition is woken by its release: only the operation's own end is timed. */
            p->retry_at = p->busy && !p->interrupted ? end : efs_wait_now_ms() + 20;
            if (p->retry_at > end)
                p->retry_at = end;
""","""            /* A held transition is woken by its release: only the operation's own end is timed. */
            p->retry_at = p->busy ? end : efs_wait_now_ms() + 20;
            if (p->retry_at > end)
                p->retry_at = end;
            pthread_mutex_lock(&mu);
""")
open(p,'w').write(s)
