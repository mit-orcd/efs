#!/usr/bin/env python3
"""Private P3-J recorder controls; production admission semantics remain unrun."""
import copy
import importlib.util
import json
import os
import tempfile
import hashlib
from unittest.mock import patch
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
HERE=ROOT/'scripts/evidence/p3j/private'
def module(name):
    spec=importlib.util.spec_from_file_location(name,HERE/(name+'.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
control=module('control');instrument=module('instrument')
class Private(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=control.produce();cls.rows=[json.loads(x) for x in cls.r['cases']['0']['raw'].splitlines()]
    def reduce(self,rows):return control.reducer.reduce(('\n'.join(json.dumps(x) for x in rows)+'\n').encode())
    def summary(self,i):return self.r['cases'][str(i)]['summary']
    def test_missing_or_malformed_source_token_refused(self):
        for token in (None,'','not-a-source','a'*63):
            rows=copy.deepcopy(self.rows);rows[0]['source_token']=token
            with self.subTest(token=token),self.assertRaisesRegex(ValueError,'source token'):self.reduce(rows)
    def test_archive_identity_is_explicit(self):
        with tempfile.TemporaryDirectory(prefix='efs-p3j-archive-') as td:
            with patch.dict(os.environ,{'EFS_SOURCE_COMMIT':'a'*40,'EFS_GIT_ID':'a'*12},clear=True):
                identity=control.source_identity(Path(td))
                self.assertEqual(identity['source_commit'],'a'*40)
                self.assertIsNone(identity['source_dirty'])
            with patch.dict(os.environ,{},clear=True):
                self.assertIsNone(control.source_identity(Path(td))['source_commit'])
            with patch.dict(os.environ,{'EFS_SOURCE_COMMIT':'invalid'},clear=True):
                with self.assertRaises(ValueError):control.source_identity(Path(td))
    def test_singletons_and_all_entry_kinds(self):
        s=self.summary(0);self.assertEqual(s['p3j_model']['modeled_entries'],1)
        self.assertEqual(s['admitted_bytes'],1048576);self.assertEqual(s['committed_entries'],5)
        self.assertEqual(s['commit_callbacks'],6);self.assertEqual(set(s['entry_tags']),{0,39,91,254})
    def test_batch(self):
        s=self.summary(1);self.assertEqual(s['admitted_bytes'],1048576);self.assertEqual(s['p3j_model']['singleton_entries'],0)
    def test_timeout_refusal_and_no_commit(self):
        for i in (2,4,6):self.assertEqual(self.summary(i)['admitted_bytes'],0)
        self.assertEqual(self.summary(2)['wait_timeouts'],1)
        self.assertEqual(self.summary(2)['accepted_proposals'],1)
        self.assertEqual(self.summary(2)['committed_entries'],0)
        self.assertEqual(self.summary(6)['accepted_proposals'],0)
    def test_failover_and_retry(self):
        self.assertEqual(self.summary(3)['leader_changed_requests'],1)
        self.assertEqual(self.summary(3)['p3j_model']['singleton_entries'],0)
        self.assertEqual(self.summary(5)['retries'],1)
        self.assertEqual(self.summary(5)['admitted_bytes'],524288)
    def test_arrival_not_ready_is_not_member(self):self.assertEqual(self.summary(7)['p3j_model']['modeled_entries'],2)
    def test_concurrent_arrivals(self):
        s=self.summary(10);self.assertEqual(s['p3j_model']['modeled_entries'],1)
        self.assertEqual(s['admitted_bytes'],1048576)
    def test_real_core_hooks(self):
        s=self.r['core_summary'];self.assertEqual(s['accepted_proposals'],4)
        self.assertEqual(s['committed_entries'],4) # three commands and election no-op
        self.assertEqual(set(s['entry_tags']),{0,39,90,91})
        self.assertEqual(s['admitted_bytes'],0) # opaque tags never become ticket bytes
    def test_missing_core_tail_and_wrong_boot(self):
        for kind,key in [('core_close','commit'),('commit','boot')]:
            r=copy.deepcopy(self.rows);next(x for x in r if x['kind']==kind)[key]+=1
            with self.assertRaises(ValueError):self.reduce(r)
    def test_cohort_partition_and_32_cap(self):
        model=control.reducer.model
        a=dict(group=0,session='a',epoch=1,seq=1)
        for key,value in [('group',1),('session','b'),('epoch',2),('seq',1)]:
            b=dict(a,seq=2);b[key]=value
            self.assertEqual(model.summarize(dict(mib=1,windows=[[a,b]]))['modeled_entries'],2)
        self.assertEqual(model.summarize(dict(mib=1,windows=[[dict(a,seq=i) for i in range(65)]]))['modeled_entries'],3)
    def test_refused_attempt_then_retry_not_coalesced(self):
        r=copy.deepcopy(self.rows)
        p=copy.deepcopy(next(x for x in r if x['kind']=='proposal'))
        p['id']=999
        result=dict(kind='proposal_result',id=999,rc=-7,index=0)
        at=next(i for i,x in enumerate(r) if x['kind']=='proposal')
        r[at:at]=[p,result]
        for i,x in enumerate(r[1:-1],1):x['seq']=i;x['ns']=i
        r[-1]['events']=len(r)-2
        self.assertEqual(self.reduce(r)['p3j_model']['singleton_entries'],1)
    def test_archive_manifest_refuses_bad_identity_and_paths(self):
        with tempfile.TemporaryDirectory(prefix='efs-p3j-manifest-') as directory:
            root=Path(directory);(root/'source.c').write_text('original')
            good=dict(source_commit='a'*40,archive_sha256='b'*64,
                      files={'source.c':hashlib.sha256(b'original').hexdigest()})
            bad=[]
            for key,value in [('source_commit','short'),('archive_sha256','bad'),('files',{})]:
                item=copy.deepcopy(good);item[key]=value;bad.append(item)
            for name in ['../escape.c','/tmp/escape.c','./source.c','source.c/../source.c']:
                item=copy.deepcopy(good);item['files']={name:hashlib.sha256(b'original').hexdigest()};bad.append(item)
            for item in bad:
                (root/'p3j-archive.json').write_text(json.dumps(item))
                with self.subTest(item=item),self.assertRaises(ValueError):instrument.source_identity(root)
            (root/'p3j-archive.json').write_text(json.dumps(good))
            self.assertIsNone(instrument.source_identity(root)['source_dirty'])
            self.assertTrue(control.source_identity(root)['archive_verified'])

    def test_archive_identity_refuses_changed_source(self):
        previous=instrument.ROOT
        with tempfile.TemporaryDirectory(prefix='efs-p3j-identity-') as directory:
            root=Path(directory);(root/'source.c').write_text('original')
            manifest=dict(source_commit='a'*40,archive_sha256='b'*64,
                          files={'source.c':hashlib.sha256(b'original').hexdigest()})
            (root/'p3j-archive.json').write_text(json.dumps(manifest))
            try:
                instrument.ROOT=root
                self.assertTrue(instrument.source_identity()['archive_verified'])
                (root/'source.c').write_text('changed')
                with self.assertRaises(ValueError):instrument.source_identity()
            finally:instrument.ROOT=previous
    def test_every_record_loss(self):
        for i in range(len(self.rows)):
            with self.subTest(i=i),self.assertRaises(ValueError):self.reduce(self.rows[:i]+self.rows[i+1:])
    def test_reorder_duplicate_trailing(self):
        for i in range(1,len(self.rows)-2):
            r=copy.deepcopy(self.rows);r[i],r[i+1]=r[i+1],r[i]
            with self.assertRaises(ValueError):self.reduce(r)
        with self.assertRaises(ValueError):self.reduce(self.rows[:3]+self.rows[2:])
        with self.assertRaises(ValueError):self.reduce(self.rows+self.rows[:1])
    def test_conflicts_and_window_lifecycle(self):
        for kind,key in [('commit','term'),('proposal_result','index'),('member','window'),('window_close','window')]:
            r=copy.deepcopy(self.rows)
            candidates=[x for x in r if x['kind']==kind]
            (candidates[2] if kind=='commit' else candidates[0])[key]+=1
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.reduce(r)
    def test_retry_conflict(self):
        r=[json.loads(x) for x in self.r['cases']['5']['raw'].splitlines()]
        [x for x in r if x['kind']=='ticket'][-1]['object']+=1
        with self.assertRaises(ValueError):self.reduce(r)
    def test_overflow_and_terminal(self):
        for i in (8,9):self.assertIn('expected_refusal',self.r['cases'][str(i)])
        for key in ('dropped','active','events'):
            r=copy.deepcopy(self.rows);r[-1][key]+=1
            with self.assertRaises(ValueError):self.reduce(r)
    def test_exact_hook_boundaries_and_refuse_drift(self):
        host=(ROOT/'src/server/raft_host.c').read_text();core=(ROOT/'src/raft/raft.c').read_text()
        patched=instrument.instrument(host)
        self.assertEqual(patched.count('uint64_t pj_proposal='),2)
        self.assertIn('pj_wait_note("timeout"',patched)
        self.assertLess(instrument.instrument_core(core).index('pj_core_commit(r->id'),instrument.instrument_core(core).index('if (is_cfg_cmd(cmd, clen))'))
        with self.assertRaises(ValueError):instrument.instrument(host.replace('    propose_q_add();',''))
if __name__=='__main__':unittest.main()
