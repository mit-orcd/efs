#!/usr/bin/env python3
"""Offline guards: no cluster, MPI process, mount, or measurement is started."""
import argparse
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import ior_scaling as h


def config():
    return dict(tag='test', np=4, mounts=1, easy_t='2m', easy_b='1g', hard_s=10,
                quota='200G', remount=True, rdma_dev=None, efsd_arg=None, phase_deadline=1800, harness_sha256='0'*64, host='fixture',
                binaries={k: '0'*64 for k in ('efsd', 'efs-fuse', 'efs-mgmt', 'ior', 'mpiexec')})


class Validation(unittest.TestCase):
    def test_bad_ranks_refused_before_launch(self):
        for np, mounts in ((5, 2), (1, 2), (0, 1), (1, 0), (-4, 2), (4, -2)):
            with self.subTest(np=np, mounts=mounts), patch.object(h.subprocess, 'Popen') as launch:
                a=argparse.Namespace(np=np, mounts=mounts)
                cell=argparse.Namespace(mnts=[None]*max(0,mounts))
                with self.assertRaises(ValueError): h.run_ior(cell, 'easy_write', 'write', [], a)
                launch.assert_not_called()
                with self.assertRaises(ValueError): h.one_run(a, 3, 1, 'test')

    def test_equal_distribution_accounting(self):
        a=argparse.Namespace(np=8, mounts=4, easy_b='1g', hard_s=10)
        self.assertEqual(h.phase_bytes(a, 'easy_write'), 8*2**30)
        self.assertEqual(h.phase_bytes(a, 'hard_write'), 8*47008*10)

    def summary(self, configs):
        with tempfile.TemporaryDirectory() as d:
            for n, cfg in zip((3,6,9), configs):
                for k in range(3):
                    p=Path(d)/f'n{n}-r{k}'; p.mkdir()
                    r=dict(members=n,valid=True,MBs={c:n*100 for c in ('easy_write','easy_read','hard_write','hard_read')})
                    if cfg is not None: r['comparison_config']=cfg
                    (p/'result.json').write_text(json.dumps(r))
            return h.summarize(d)

    def test_matching_configuration_can_summarize(self):
        self.assertEqual(self.summary([config()]*3).count('rule met'),4)

    def test_each_incompatible_axis_refused(self):
        for key,value in dict(tag='candidate',np=8,mounts=2,easy_t='1m',easy_b='2g',hard_s=11,
                              phase_deadline=900,harness_sha256='1'*64,quota='100G',remount=False,rdma_dev='mlx5_0',efsd_arg=['--other'],host='elsewhere',
                              binaries={k:'1'*64 for k in config()['binaries']}).items():
            with self.subTest(key=key):
                changed=config(); changed[key]=value
                with self.assertRaisesRegex(ValueError,'incompatible'):
                    self.summary([config(),changed,config()])

    def test_missing_identity_refused(self):
        with self.assertRaisesRegex(ValueError,'missing complete'):
            self.summary([None]*3)
        cfg=config(); cfg['binaries']['efsd']='unknown'
        with self.assertRaisesRegex(ValueError,'binary hashes'):
            self.summary([cfg]*3)

    def test_binary_change_changes_identity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            for name in config()['binaries']: (p/name).write_bytes(b'fixture')
            a=argparse.Namespace(**{k:v for k,v in config().items() if k not in ('host','binaries','harness_sha256')},tree=d,ior=str(p/'ior'),mpiexec=str(p/'mpiexec'))
            before=h.measurement_config(a)
            (p/'efsd').write_bytes(b'changed fixture')
            after=h.measurement_config(a)
            self.assertNotEqual(h.comparison_key({'comparison_config':before}),h.comparison_key({'comparison_config':after}))

if __name__=='__main__': unittest.main()
