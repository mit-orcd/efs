#!/usr/bin/env python3
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/soak'))
import fixture_archive as archive


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()/'run';self.root.mkdir()
        self.source='a'*40;self.names=('node','client-a','workload','coverage')
        for n in archive.RAW_DIRS:(self.root/n).mkdir()
        for n in archive.BINARIES:(self.root/'bin'/n).write_bytes(b'test binary '+n.encode())
        hashes={n:archive.digest(self.root/'bin'/n) for n in archive.BINARIES}
        (self.root/'run.json').write_text(json.dumps(dict(source=self.source,remote_root=str(self.root),binaries=hashes)))
        (self.root/'workload').mkdir()
        (self.root/'workload/status.json').write_text('{"status":"STOPPED_WITH_ISSUES","fail":2,"transactions":15}')
        (self.root/'coverage-state.json').write_text('{"state":"HALTED_TIMEOUT","rounds":3}')
        (self.root/'node.exit').write_text('0\n')
        (self.root/'node.log').write_text('outcome=unknown example\n'*100)
        (self.root/'service.py').write_text('# reproduction harness\n')
        (self.root/'store/payload').write_bytes(b'raw payload')
        self.checks=0

    def verify(self):
        self.checks+=1
        return {'units':{'node':'inactive'},'live':{'mounts':[],'processes':[]}}

    def collect(self):return archive.collect(self.root,self.source,self.names,self.verify)
    def prune(self,receipt):return archive.prune(self.root,self.source,self.names,receipt,self.verify)

    def test_collect_and_prune_preserves_compact_evidence(self):
        receipt=self.collect()
        self.assertEqual(receipt['workload']['fail'],2)
        self.assertEqual(len(receipt['error_lines']),64)
        self.assertEqual(receipt['space']['store_bytes'],11)
        for _ in range(2):self.assertTrue(self.prune(receipt)['pruned'])
        self.assertEqual(self.checks,5)
        self.assertEqual(json.loads((self.root/'final-receipt.json').read_text()),receipt)
        self.assertTrue((self.root/'service.py').exists())
        self.assertTrue((self.root/'workload/status.json').exists())
        for n in archive.RAW_DIRS:self.assertFalse((self.root/n).exists())
        self.assertFalse((self.root/'node.log').exists())

    def test_append_lock_attribution_survives_compaction(self):
        maximum=str(2**64-1)
        line='flush-prepare-fail ino='+maximum+' stage=append-lock rc=-13 '
        line+=' '.join(k+'='+maximum for k in ('start_ms','wb_return_ms',
            'lock_entry_ms','lock_return_ms','inherited_deadline_ms',
            'effective_deadline_ms'))
        line+=' stripe=63 deadline_before_attempt=1'
        self.assertLess(len(line),600)
        (self.root/'node.log').write_text(line+'\n')
        receipt=self.collect()
        self.assertEqual(receipt['error_lines'],[line])
        self.prune(receipt)
        self.assertEqual(json.loads((self.root/'final-receipt.json').read_text())['error_lines'],[line])

    def test_live_fixture_refuses_before_delete(self):
        receipt=self.collect()
        def live():raise ValueError('still mounted')
        with self.assertRaises(ValueError):archive.prune(self.root,self.source,self.names,receipt,live)
        self.assertTrue((self.root/'store/payload').exists())

    def test_changed_binary_and_foreign_receipt(self):
        receipt=self.collect()
        with self.assertRaises(ValueError):self.prune(dict(receipt,source='b'*40))
        (self.root/'bin/efsd').write_bytes(b'changed')
        with self.assertRaises(ValueError):self.prune(receipt)
        self.assertTrue((self.root/'store/payload').exists())

    def test_partial_prune_resumes_from_saved_receipt(self):
        receipt=self.collect();original=archive.shutil.rmtree
        def fail(path):
            if path.name=='bin':raise OSError('injected interruption')
            original(path)
        with patch.object(archive.shutil,'rmtree',fail):
            with self.assertRaises(OSError):self.prune(receipt)
        self.assertFalse((self.root/'store').exists())
        self.assertTrue((self.root/'final-receipt.json').exists())
        self.assertTrue(self.prune(receipt)['pruned'])

    def test_symlink_and_oversize_log_refuse(self):
        receipt=self.collect()
        (self.root/'tmp').rmdir();(self.root/'tmp').symlink_to(self.root.parent,target_is_directory=True)
        with self.assertRaises(ValueError):self.prune(receipt)
        self.assertTrue((self.root/'store/payload').exists())
        (self.root/'node.log').write_bytes(b'x'*1048577)
        with self.assertRaises(ValueError):self.collect()

    def test_receipt_save_failure_preserves_raw(self):
        receipt=self.collect()
        with patch.object(archive,'save_receipt',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):self.prune(receipt)
        self.assertTrue((self.root/'store/payload').exists())


if __name__=='__main__':unittest.main()
