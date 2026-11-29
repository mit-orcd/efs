#!/usr/bin/env python3
"""Deterministic phase attribution of extracted production GET/PUT control flow.
No cluster, sockets, payload files, threads, or wall-time performance claims.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
ROOT = Path(__file__).resolve().parents[3]

def replace_function(code, name, body):
    start = code.index(name + '(')
    opening = code.index('{', start)
    depth = 1
    end = opening + 1
    while depth:
        depth += (code[end] == '{') - (code[end] == '}')
        end += 1
    return code[:opening] + '{' + body + '}' + code[end:]

def source(test):
    path = ROOT / 'tests' / test
    ns = {'__file__': str(path)}
    text = path.read_text()
    exec(compile(text[:text.index('with tempfile.TemporaryDirectory')], str(path), 'exec'), ns)
    return ns['code'].split('int main(void){', 1)[0]

common = '''
static unsigned scenario;
static uint64_t checkout_ms, send_ms, reply_ms, second_send, backpressure_ms;
static void delay_phase(uint64_t *sum, unsigned phase, int first) {
 unsigned ms=first && scenario==phase ? (phase==1?40:phase==2?30:20):0;
 *sum+=ms; now+=ms;
}
'''
get = source('test_get_pair_readiness.py')
get = get.replace('static uint64_t now=10000;', 'static uint64_t now=10000;' + common)
get = replace_function(get, 'efs_client_conn_get', 'delay_phase(&checkout_ms,1,n==1);return &connections[n-1];')
get = replace_function(get, 'efs_conn_send_msg', '(void)t;(void)p;(void)n;delay_phase(&send_ms,2,c==&connections[0]);if(c==&connections[1])second_send=now-10000;return 0;')
get = replace_function(get, 'efs_conn_reply_watch_quick', '(void)c;return EFS_CONN_REPLY_READY;')
get = replace_function(get, 'get_one_reply', 'delay_phase(&reply_ms,3,c==&connections[0]);healthy_read++;j->rc=EFS_OK;j->len=j->frag_len;return 0;')
get = replace_function(get, 'efs_client_conn_release', 'assert(c==&connections[n-1]);releases++;')
get = replace_function(get, 'efs_client_node_note_ok', '(void)n;')
get += r'''
int main(void){
 for(scenario=0;scenario<4;scenario++) {
  now=10000;deadline=15000;checkout_ms=send_ms=reply_ms=second_send=0;releases=healthy_read=0;
  struct frag_get_job j[2]={{.node=1,.frag_len=65536},{.node=2,.frag_len=65536}};
  get_two_parallel_run(j);
  assert(releases==2&&healthy_read==2&&!drops&&deadline==15000);
  assert(j[0].rc==EFS_OK&&j[1].rc==EFS_OK&&j[0].len==65536&&j[1].len==65536);
  assert(second_send==checkout_ms+send_ms+backpressure_ms&&now-10000==checkout_ms+send_ms+reply_ms+backpressure_ms);
  printf("GET %u %llu %llu %llu %llu %llu %llu\n",scenario,checkout_ms,send_ms,reply_ms,backpressure_ms,second_send,now-10000);
 }
}
'''
put = source('test_put_reply_deadline.py')
put = put.replace('static uint64_t deadline;', 'static uint64_t deadline;static uint64_t now=10000;' + common)
put = put.replace('static uint64_t report_clock_ms', 'static int virtual_clock(clockid_t id,struct timespec*t){(void)id;t->tv_sec=now/1000;t->tv_nsec=now%1000*1000000;return 0;}\n#define clock_gettime virtual_clock\nstatic uint64_t report_clock_ms')
put = replace_function(put, 'report_clock_ms', 'return now;')
put = replace_function(put, 'efs_client_conn_get', 'delay_phase(&checkout_ms,1,n==1);checkouts++;return &conns[n-1];')
put = replace_function(put, 'efs_conn_send_msg_parts', '(void)t;(void)a;(void)an;(void)b;(void)bn;delay_phase(&send_ms,2,c==&conns[0]);if(c==&conns[1])second_send=now-10000;sends++;return 0;')
put = replace_function(put, 'efs_conn_reply_watch_quick', '(void)c;return EFS_CONN_REPLY_READY;')
put = replace_function(put, 'efs_conn_recv_put_reply', 'delay_phase(&reply_ms,3,c==&conns[0]);(void)full;*epoch=123;*ack=0;*t=EFS_MSG_PUT_CHUNK_REPLY;*status=EFS_PUT_CHUNK_OK;*path=0xff;return 0;')
put = replace_function(put, 'test_poll', 'assert(n==1 && f[0].events==POLLOUT);if(scenario==4 && f[0].fd==10){assert(t==100);now+=t;backpressure_ms+=t;return 0;}f[0].revents=POLLOUT;return 1;')
put += r'''
int main(void){
 for(scenario=0;scenario<5;scenario++) {
  now=10000;deadline=15000;checkout_ms=send_ms=reply_ms=second_send=backpressure_ms=0;releases=sends=checkouts=0;
  for(unsigned i=0;i<3;i++){conns[i].rc=scenario==4?NULL:(void*)1;conns[i].fd=10+i;}
  g_client.export_id=1;struct efs_put_ticket ticket={.ino=1,.nodes={1,2,3},.fragment_len=1};
  const uint8_t *fragments[3]={0};int failed[3],acked[3]={0},quota[3]={0};uint64_t seq[3]={0},epoch[3]={0},pos[3]={0};
  int rc=put_fragments_parallel_once(&ticket,fragments,failed,acked,quota,seq,epoch,pos);
  assert(rc==EFS_OK&&releases==3&&sends==(scenario==4?2:3)&&checkouts==3&&!drops&&!fails&&deadline==15000);
  for(unsigned i=0;i<3;i++){if(scenario==4&&i==0)assert(!acked[i]&&failed[i]==2);else assert(acked[i]&&epoch[i]==123);}
  assert(second_send==checkout_ms+send_ms+backpressure_ms&&now-10000==checkout_ms+send_ms+reply_ms+backpressure_ms);
  if(scenario==4)assert(backpressure_ms==100);
  printf("PUT %u %llu %llu %llu %llu %llu %llu\n",scenario,checkout_ms,send_ms,reply_ms,backpressure_ms,second_send,now-10000);
 }
}
'''
print('operation scenario checkout_ms send_ms reply_ms backpressure_ms second_send_ms total_ms (virtual time)', flush=True)
with tempfile.TemporaryDirectory(prefix='efs-p3-ab-') as d:
    for name, code in [('get', get), ('put', put)]:
        # uint64_t format is platform-specific; cast only the diagnostic values.
        code = code.replace('scenario,checkout_ms,send_ms,reply_ms,backpressure_ms,second_send,now-10000', 'scenario,(unsigned long long)checkout_ms,(unsigned long long)send_ms,(unsigned long long)reply_ms,(unsigned long long)backpressure_ms,(unsigned long long)second_send,(unsigned long long)(now-10000)')
        p=Path(d)/f'{name}.c'; p.write_text(code)
        subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-O2','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-Wno-unused-variable','-I'+str(ROOT/'include'),'-I'+str(ROOT/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
        subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
