#!/usr/bin/env python3
"""Reject four broken read-proof lifetime rules; raw evidence goes outside Git.
Usage: python3 scripts/evidence/v4/read_proof_lifecycle_mutations.py /absolute/evidence/path
Requires a C compiler with AddressSanitizer/UBSan; does not modify production files.
"""
from pathlib import Path
import os
import shlex
import subprocess
import sys
root=Path(__file__).resolve().parents[3]
out=Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)
cases=[('registration','read_proof.c','if (!host_read_floor_ready(&v, &floor, want, round, admitted_term, proof_only)) {','if (1) {','test_publication_before_registration_never_parks'),('first_reply','read_proof.c','if (!w->done && w->need<=round) {','if (w->need<=round) {','test_coalescer_freezes_first_reply_across_delayed_delivery'),('join','read_index_pair_remote.h','while(!worker->done)pthread_cond_wait(&worker->cv,&host_read_pair_mu);','/* mutant: skip helper join */','test_pair_failure_drains_helper_before_host_free'),('timeout_unlink','read_proof.c','if (pthread_cond_timedwait(&c->cv,&c->mu,end)==ETIMEDOUT && !w.done) {\n            host_ri_remove(c,&w);','if (pthread_cond_timedwait(&c->cv,&c->mu,end)==ETIMEDOUT && !w.done) {','test_coalescer_timeout_detaches_before_late_completion')]
for name,file,old,new,selector in cases:
    d=out/name;d.mkdir(exist_ok=True)
    for f in ['read_proof.c','read_index_pair_remote.h']:
        text=(root/'src/server'/f).read_text()
        if f==file:
            assert text.count(old)==1
            text=text.replace(old,new)
        (d/f).write_text(text)
    cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-g','-O1','-fsanitize=address,undefined','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/server'),'-include',str(root/'tests/read_proof_wait_probe.h'),str(root/'tests/test_read_proof.c'),str(d/'read_proof.c'),str(root/'src/server/group_view.c'),'-o',str(d/'test')]
    with (d/'build.log').open('w') as log: subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,check=True)
    with (d/'run.log').open('w') as log:
        try: result=subprocess.run([str(d/'test'),selector],stdout=log,stderr=subprocess.STDOUT,timeout=10); rc=result.returncode
        except subprocess.TimeoutExpired: rc='TIMEOUT'
    print(name,rc)
    assert rc != 0
