#!/usr/bin/env python3
"""Run real startup/admission with shuffled member IDs and bounded RPC time."""
import ast
import json
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
import os

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests/live'))
SOURCE=Path(os.environ.get('EFS_GC_START_SOURCE',ROOT/'tests/live/gc_reclamation.py'))


def status(member,role,leader,host2=1,malformed=False):
    if malformed:return 'not a status'
    return ('node %d root=1\n'%member+''.join(
        ' group %d hosted=%d role=%s leader=%d term=2 commit=12 applied=12 voters=0x1ff joint=0 retired=0\n'%
        (group,1 if group==0 else host2,role if group==0 else ('FOLLOWER' if host2 else '-'),leader)
        for group in (0,2)))


def exercise(*,never=False,refused=False,malformed=False,wrong=False):
    tree=ast.parse(SOURCE.read_text())
    selected=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('start','place_single_host')]
    ns={'re':re,'json':json};exec(compile(ast.Module(body=selected,type_ignores=[]),str(SOURCE),'exec'),ns)
    now=[0.];transfers=[];timeouts=[];reads=[];sleeps=[];handles=[]
    members=[7,3,9,5] # endpoint order is deliberately not member-ID order
    def command(argv,**kwargs):
        remaining=kwargs['timeout'];timeouts.append(remaining);assert 0<remaining<=5
        now[0]+=.05
        if argv[1]=='raft-step-down':
            transfers.append(argv[2:]);return SimpleNamespace(returncode=1 if refused else 0,stdout='rc=-13' if refused else 'rc=0',stderr='')
        index=int(argv[2].split(':')[1])-19000;reads.append(index)
        ready=bool(transfers) and not never;leader=7 if ready else 3
        role='LEADER' if members[index]==leader else 'FOLLOWER'
        return SimpleNamespace(returncode=0,stdout=status(members[index],role,leader-1,
            host2=int(wrong) if index==0 else 1,malformed=malformed),stderr='')
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        def launch(*args,**kwargs):
            proc=Mock();proc.poll.return_value=None;return proc
        def wait(predicate,label,seconds):
            assert seconds==30;assert predicate()
        ns.update(os=SimpleNamespace(path=SimpleNamespace(join=os.path.join,exists=lambda p:True)),  # K498: stores already founded
                      a=SimpleNamespace(applied_checkpoint_replay_only=False,kv_wal_persistence_only=False,
            port=19000,storage_roots=1,server_binary=None,fixture_quota='1G',expiry=False,
            storage_session_fence_fault=False,put_barrier_fault=False,transaction_apply_retry=False,compactor_pressure=False),
            roots=[root/str(i) for i in range(4)],joined={1,2,3},source=root,work=root,
            handles=handles,servers=[],env={},subprocess=SimpleNamespace(Popen=launch,run=command),
            socket=SimpleNamespace(create_connection=MagicMock()),wait=wait,
            time=SimpleNamespace(monotonic=lambda:now[0],sleep=lambda value:sleeps.append(value)))
        try:
            ns['start'](prefer_single_host=True)
            if never or refused or malformed or wrong:return
            assert transfers==[['127.0.0.1:19001','0','7']],transfers
            proof=json.loads((root/'single-host-placement.json').read_text())
            assert proof['target_member']==7 and proof['transferred']
            assert not sleeps,sleeps
            assert reads[:4]==[0,1,2,3] and len(reads)>=8
            assert now[0]<=5 and all(b<a for a,b in zip(timeouts,timeouts[1:])),timeouts
        finally:
            for handle in handles:handle.close()


exercise()
for case in ('never','refused','malformed','wrong'):
    try:exercise(**{case:True})
    except (AssertionError,TimeoutError):pass
    else:raise AssertionError(case+' did not fail closed')
print('preferred restart: real startup, discovered leader/member IDs, checked transfer,5s shared deadline and strict refusal PASS')
