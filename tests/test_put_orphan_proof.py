#!/usr/bin/env python3
"""K139: the group's orphan proof (host_put_orphan_proof): one ReadIndex per batch, a bit only for a ticket whose orphan record exists."""
from pathlib import Path
import subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host');a=s.index('static int host_put_orphan_proof(');b=s.index('\n}\n',a)+3
code=r'''
#include "efs/common.h"
#include "efs/meta_cmd.h"
#include "efs/put_ticket.h"
#include "efs/put_orphan.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
struct efs_raft_host {struct efs_kv *kv;};
static unsigned reads,nget;static int read_rc,get_rc_other;static uint64_t has;
static int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;(void)hint;reads++;return read_rc;}
int efs_put_ticket_decode(const uint8_t*w,uint32_t n,struct efs_put_ticket*t){assert(n==EFS_PUT_TICKET_WIRE_LEN);memset(t,0,sizeof(*t));t->id.seq=w[0];t->ci=w[1];return w[2]?EFS_ERR_PROTO:EFS_OK;}
static uint8_t put_ticket_group(const struct efs_put_ticket*t){return (uint8_t)t->ci;}
int efs_put_ticket_orphan_get(struct efs_kv*k,const struct efs_put_ticket*t,uint32_t*a){(void)k;(void)a;nget++;return has>>t->id.seq&1?EFS_OK:get_rc_other;}
''' + s[a:b] + r'''
static uint8_t cmd[2+EFS_PUT_ORPHAN_BATCH_MAX*EFS_PUT_TICKET_WIRE_LEN];
static int run(unsigned n,unsigned group,uint64_t *mask){
 struct efs_raft_host host={0};int hint=-1;memset(cmd,0,sizeof(cmd));cmd[0]=EFS_MD_REQ_PUT_ORPHAN_PROOF;cmd[1]=(uint8_t)n;
 for(unsigned i=0;i<n;i++){cmd[2+i*EFS_PUT_TICKET_WIRE_LEN]=(uint8_t)i;cmd[3+i*EFS_PUT_TICKET_WIRE_LEN]=(uint8_t)group;}
 *mask=0;return host_put_orphan_proof(&host,cmd,2+n*EFS_PUT_TICKET_WIRE_LEN,(uint8_t)group,&hint,mask);
}
static void reset(void){reads=nget=0;read_rc=0;get_rc_other=EFS_ERR_NOT_FOUND;has=0;}
int main(void){uint64_t m;
 /* a record for tickets 1, 3 and 5 only: exactly those bits, one ReadIndex */
 reset();has=0x2a;assert(!run(6,2,&m)&&m==0x2a&&reads==1&&nget==6);
 /* a live ticket: no record, no bit */
 reset();assert(!run(4,2,&m)&&!m&&reads==1);
 /* a record that names another body (PROTO), or an unreadable one, is no proof */
 reset();has=1;get_rc_other=EFS_ERR_PROTO;assert(!run(2,2,&m)&&m==1);
 reset();has=1;get_rc_other=EFS_ERR_IO;assert(run(2,2,&m)==EFS_ERR_IO);
 /* no ReadIndex: no read of the records and no proof */
 reset();has=~0ull;read_rc=EFS_ERR_NOT_PRIMARY;assert(run(3,2,&m)==EFS_ERR_NOT_PRIMARY&&!m&&!nget);
 /* malformed: length, count, ticket, or a ticket of another group: refused before any read */
 reset();has=~0ull;{struct efs_raft_host host={0};int hint;
  assert(host_put_orphan_proof(&host,cmd,2,2,&hint,&m)==EFS_ERR_INVAL);
  assert(run(1,2,&m)==EFS_OK);
  cmd[1]=0;assert(host_put_orphan_proof(&host,cmd,2+EFS_PUT_TICKET_WIRE_LEN,2,&hint,&m)==EFS_ERR_INVAL);
  cmd[1]=EFS_PUT_ORPHAN_BATCH_MAX+1;assert(host_put_orphan_proof(&host,cmd,2+(EFS_PUT_ORPHAN_BATCH_MAX+1)*EFS_PUT_TICKET_WIRE_LEN,2,&hint,&m)==EFS_ERR_INVAL);
  cmd[1]=2;assert(host_put_orphan_proof(&host,cmd,2+EFS_PUT_TICKET_WIRE_LEN,2,&hint,&m)==EFS_ERR_INVAL);}
 reset();has=~0ull;assert(run(2,2,&m)==EFS_OK);reads=nget=0;
 {struct efs_raft_host host={0};int hint;cmd[3+EFS_PUT_TICKET_WIRE_LEN]=9;assert(host_put_orphan_proof(&host,cmd,2+2*EFS_PUT_TICKET_WIRE_LEN,2,&hint,&m)==EFS_ERR_INVAL&&!reads&&!nget);
  cmd[3+EFS_PUT_TICKET_WIRE_LEN]=2;cmd[4+EFS_PUT_TICKET_WIRE_LEN]=1;assert(host_put_orphan_proof(&host,cmd,2+2*EFS_PUT_TICKET_WIRE_LEN,2,&hint,&m)==EFS_ERR_INVAL&&!reads);}
 puts("PUT orphan proof: one ReadIndex per batch, a bit only for an existing orphan record, malformed or foreign-group batches refused PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-put-orphan-proof-') as d:
 p=Path(d)/'test.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
