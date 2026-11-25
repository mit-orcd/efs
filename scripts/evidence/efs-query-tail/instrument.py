#!/usr/bin/env python3
"""Temporary diagnostic instrumentation of src/server/raft_host.c on a TEST-HOST COPY of the tree (never committed).
usage: instrument.py TREE   - adds `q1-query:` log lines to server_raft_host_query_page and query_page_acquire."""
import sys
p = sys.argv[1] + '/src/server/raft_host.c'
s = open(p).read()
def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)
# why acquire refuses BUSY
sub("    else if (session && session->busy) rc=EFS_ERR_BUSY;\n    else if (!session && !empty) rc=EFS_ERR_BUSY;\n",
    "    else if (session && session->busy) {rc=EFS_ERR_BUSY;efs_telemetry_log(0,\"q1-query: acquire-busy-session root=%llu op=%u age_ms=%llu born_ms=%llu\\n\",(unsigned long long)req->base.root,(unsigned)req->base.operation,(unsigned long long)(now-session->touched),(unsigned long long)(now-session->born));}\n"
    "    else if (!session && !empty) {rc=EFS_ERR_BUSY;{unsigned nb=0,ni=0;uint64_t maxidle=0;for(unsigned k=0;k<HOST_QUERY_PAGE_SESSIONS;k++){struct query_page_session *z=&query_page_sessions[k];if(z->busy)nb++;else ni++;if(!z->busy&&now-z->touched>maxidle)maxidle=now-z->touched;}rc=EFS_ERR_BUSY;efs_telemetry_log(0,\"q1-query: acquire-table-full root=%llu op=%u busy=%u idle=%u max_idle_ms=%llu\\n\",(unsigned long long)req->base.root,(unsigned)req->base.operation,nb,ni,(unsigned long long)maxidle);}}\n")
# per-phase timing of one page request
sub("    int created=0;\n    struct query_page_session *session=NULL;\n    const char *request_stage=\"page-admission\";\n    int rc=query_page_acquire(req,&session,&created);\n    uint16_t primary=0;\n    if (!rc && created) { request_stage=\"page-fresh-capture\";rc=server_raft_host_query_read(query_page_capture,session,&primary); }\n",
    "    int created=0;\n    struct query_page_session *session=NULL;\n    const char *request_stage=\"page-admission\";\n    uint64_t q1_t0=query_mono_ms();\n    int rc=query_page_acquire(req,&session,&created);\n    uint64_t q1_t1=query_mono_ms();\n    uint16_t primary=0;\n    if (!rc && created) { request_stage=\"page-fresh-capture\";rc=server_raft_host_query_read(query_page_capture,session,&primary); }\n    uint64_t q1_t2=query_mono_ms();\n    if(q1_t2-q1_t0>=300)efs_telemetry_log(0,\"q1-query: slow-capture root=%llu op=%u limit=%u token=%d created=%d rc=%d acquire_ms=%llu capture_ms=%llu\\n\",(unsigned long long)req->base.root,(unsigned)req->base.operation,(unsigned)req->limit,req->token!=0,created,rc,(unsigned long long)(q1_t1-q1_t0),(unsigned long long)(q1_t2-q1_t1));\n")
sub("    *out=reply;*len=sizeof(*reply)+reply->text_len;\n    query_page_release(session,(created && rc) || (!rc && !req->limit));\n",
    "    *out=reply;*len=sizeof(*reply)+reply->text_len;\n    {uint64_t q1_t3=query_mono_ms();if(q1_t3-q1_t0>=300)efs_telemetry_log(0,\"q1-query: slow-page root=%llu op=%u limit=%u rc=%d stage=%s total_ms=%llu\\n\",(unsigned long long)req->base.root,(unsigned)req->base.operation,(unsigned)req->limit,rc,request_stage,(unsigned long long)(q1_t3-q1_t0));}\n    if(!req->limit)efs_telemetry_log(0,\"q1-query: close root=%llu op=%u token_owner=%u rc=%d\\n\",(unsigned long long)req->base.root,(unsigned)req->base.operation,(unsigned)(req->token>>56),rc);\n    query_page_release(session,(created && rc) || (!rc && !req->limit));\n")
# idle-lease expiries (a session nobody closed)
sub("        if (!p->busy && p->token && query_export_expired(now,p->touched,p->born)) retired[count++]=query_page_clear(p);\n",
    "        if (!p->busy && p->token && query_export_expired(now,p->touched,p->born)) {efs_telemetry_log(0,\"q1-query: lease-expired idle_ms=%llu born_ms=%llu\\n\",(unsigned long long)(now-p->touched),(unsigned long long)(now-p->born));retired[count++]=query_page_clear(p);}\n")
sub("            (force || query_export_expired(now,session->touched,session->born))) retired[count++]=query_page_clear(session);\n",
    "            (force || query_export_expired(now,session->touched,session->born))) {if(!force)efs_telemetry_log(0,\"q1-query: lease-expired idle_ms=%llu born_ms=%llu\\n\",(unsigned long long)(now-session->touched),(unsigned long long)(now-session->born));retired[count++]=query_page_clear(session);}\n")
open(p, 'w').write(s)
c = sys.argv[1] + '/src/client/efs_fuse/find_res.c'
t = open(c).read()
old = "if (g_find_work>=2) { pthread_mutex_unlock(&g_find_work_mu);return -EBUSY; }"
if t.count(old) == 1:   # unfixed client: log each refusal with what it was
    t = t.replace(old, "if (g_find_work>=2) { pthread_mutex_unlock(&g_find_work_mu);fprintf(stderr,\"q1-client: find-work-busy close=%d\\n\",command.token && !command.limit);return -EBUSY; }")
else:                   # fixed client: log each close that is admitted over the cap
    old = "if (g_find_work>=2 && !close_only) { pthread_mutex_unlock(&g_find_work_mu);return -EBUSY; }"
    assert t.count(old) == 1
    t = t.replace(old, "if (g_find_work>=2 && close_only) fprintf(stderr,\"q1-client: close-over-cap\\n\");\n    " + old)
open(c, 'w').write(t)
print('instrumented', p, c)
