#!/usr/bin/env python3
"""Bounded-window design witness, not a blocking-FLOCK implementation/test pass.

Show why adding a CANCEL opcode to the current completed-result window alone
cannot guarantee a terminal record without client admission: an unseen low sequence may have no cache
slot while higher completed calls pin all 16 slots behind its ACK. Also show
that reserving a slot first avoids that particular capacity failure. This does
not authorize treating PENDING as completed or change any production code.
The sequence-17 case is excluded by the current client while sequence 1 retains
its slot; tests/test_u4_wait_terminal.py checks that actual admission path.
"""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,sys
root=Path(__file__).resolve().parents[3]
if len(sys.argv)!=2:raise SystemExit('usage: wait_cancel_capacity.py NEW_RAW_DIRECTORY_OUTSIDE_REPOSITORY')
out=Path(sys.argv[1]).resolve()
if out.exists() or out==root or root in out.parents:raise SystemExit('new raw directory outside repository required')
out.mkdir(parents=True)
source=r'''
#include "efs/opid.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static struct efs_opid_req req(uint64_t seq){struct efs_opid_req q={.id={.client_uuid={1},.session_epoch=1,.seq=seq},.ack=0};return q;}
int main(void){uint8_t current[EFS_OPID_VAL_MAX],next[EFS_OPID_VAL_MAX],saved[EFS_OPID_VAL_MAX];uint32_t cn=0,n;
 /* Sequence 1 is still owned by a waiting caller; contiguous ACK must stay
  * zero. Bypassing the current client admission lets 16 higher calls complete.
  * This is not reachable while the actual client retains sequence 1. */
 for(uint64_t seq=2;seq<=17;seq++){struct efs_opid_req q=req(seq);struct efs_opid_reply r={.rc=EFS_OK,.ino=42};n=sizeof(next);assert(!efs_opid_fold(current,cn,q.id.client_uuid,1,&q,&r,next,&n));memcpy(current,next,n);cn=n;}
 struct efs_opid_req low=req(1);struct efs_opid_reply reply={0};assert(!efs_opid_probe(current,cn,&low.id,&reply));memcpy(saved,current,cn);
 /* Any terminal result has the same capacity need; STALE is just a model
  * placeholder, not a newly defined cancellation status. */
 struct efs_opid_reply terminal={.rc=EFS_ERR_STALE,.ino=42};n=sizeof(next);
 assert(efs_opid_fold(current,cn,low.id.client_uuid,1,&low,&terminal,next,&n)==EFS_ERR_NOMEM);
 assert(!memcmp(saved,current,cn)&&!efs_opid_probe(current,cn,&low.id,&reply));
 for(uint64_t seq=2;seq<=17;seq++){struct efs_opid_req q=req(seq);assert(efs_opid_probe(current,cn,&q.id,&reply)==1&&reply.rc==EFS_OK);}
 /* Counterexample to an overly broad impossibility claim: an explicit
  * earlier reservation could reuse its existing cache entry. Current
  * completed-result semantics do not define such a PENDING reservation. */
 cn=0;for(uint64_t seq=1;seq<=16;seq++){struct efs_opid_req q=req(seq);struct efs_opid_reply r={.rc=seq==1?EFS_ERR_BUSY:EFS_OK,.ino=42};n=sizeof(next);assert(!efs_opid_fold(current,cn,q.id.client_uuid,1,&q,&r,next,&n));memcpy(current,next,n);cn=n;}
 n=sizeof(next);assert(!efs_opid_fold(current,cn,low.id.client_uuid,1,&low,&terminal,next,&n));assert(efs_opid_probe(next,n,&low.id,&reply)==1&&reply.rc==EFS_ERR_STALE);
 puts("DESIGN WITNESS: an unseen low-sequence terminal result cannot fit behind 16 higher results with ACK 0; an earlier reserved entry can be completed without extra space");return 0;}
'''
p=out/'capacity.c';p.write_text(source);exe=out/'capacity';cmd=shlex.split(os.environ.get('CC','cc'))+['-std=c11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),str(root/'src/sim/opid.c'),'-o',str(exe)]
r=subprocess.run(cmd,capture_output=True,text=True);(out/'build.log').write_text(r.stdout+r.stderr);record={'compile':cmd,'build_exit':r.returncode,'sources':{'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'opid_sha256':hashlib.sha256((root/'src/sim/opid.c').read_bytes()).hexdigest(),'harness_sha256':hashlib.sha256(p.read_bytes()).hexdigest()}}
if not r.returncode:
 r=subprocess.run([str(exe)],capture_output=True,text=True,timeout=5);record.update(run=[str(exe)],run_exit=r.returncode,binary_sha256=hashlib.sha256(exe.read_bytes()).hexdigest());(out/'run.log').write_text(r.stdout+r.stderr);print(r.stdout,end='')
(out/'record.json').write_text(json.dumps(record,indent=2)+'\n')
raise SystemExit(0 if record.get('build_exit')==0 and record.get('run_exit')==0 else 1)
