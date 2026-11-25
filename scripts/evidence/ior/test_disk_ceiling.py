#!/usr/bin/env python3
"""Disk-ceiling ownership controls using only a tiny stub fio; never real I/O load."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT=Path(__file__).with_name('disk_ceiling.sh')
STUB='''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args=dict(a[2:].split('=',1) for a in sys.argv[1:] if '=' in a)
trace=Path(os.environ['STUB_TRACE'])
previous=trace.read_text().splitlines() if trace.exists() else []
n=len(previous)+1
with trace.open('a') as f: f.write(json.dumps(args)+'\\n')
d=Path(args['directory'])
(d/'ceil.0.0').write_text('stub payload '+str(n))
if os.environ.get('STUB_EXTRA'): (d/'keep-evidence').write_text('do not delete')
print(('READ' if args['rw']=='read' else 'WRITE')+': bw=1MiB/s')
if int(os.environ.get('STUB_FAIL_AT','0'))==n: sys.exit(19)
'''


class DiskOwnership(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='efs fio ownership ')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();self.parent=self.root/'existing parent';self.parent.mkdir()
        (self.parent/'ceil.sentinel').write_bytes(b'preexisting unrelated bytes\0\xff')
        (self.parent/'ceil.directory').mkdir()
        (self.parent/'ceil.directory'/'sentinel').write_text('nested untouched')
        self.before=self.snapshot()
        self.bin=self.root/'bin';self.bin.mkdir()
        fio=self.bin/'fio';fio.write_text(STUB);fio.chmod(0o700)
        self.trace=self.root/'stub.jsonl'

    def snapshot(self):
        return {str(p.relative_to(self.parent)):(p.stat().st_mode,p.read_bytes() if p.is_file() else None)
                for p in self.parent.rglob('*')}

    def run_helper(self,fail=0,extra=False,parent=None):
        return subprocess.run(['bash',str(SCRIPT),str(parent or self.parent),'1m'],
            env=dict(os.environ,PATH=str(self.bin)+os.pathsep+os.environ['PATH'],STUB_TRACE=str(self.trace),
                     STUB_FAIL_AT=str(fail),STUB_EXTRA='yes' if extra else ''),
            capture_output=True,text=True,timeout=10)

    def records(self):
        return [json.loads(line) for line in self.trace.read_text().splitlines()]

    def assert_sentinels(self):
        now=self.snapshot()
        for name,content in self.before.items():self.assertEqual(now[name],content)

    def test_success_removes_only_exclusive_child(self):
        r=self.run_helper();self.assertEqual(r.returncode,0,r.stderr)
        rows=self.records();self.assertEqual(len(rows),5)
        dirs={Path(row['directory']) for row in rows};self.assertEqual(len(dirs),1)
        child=dirs.pop();self.assertEqual(child.parent,self.parent);self.assertNotEqual(child,self.parent)
        self.assertFalse(child.exists());self.assertEqual(self.snapshot(),self.before)
        self.assertEqual([row['rw'] for row in rows],['write']*4+['read'])

    def test_failure_at_every_fio_step_retains_failed_files_and_sentinels(self):
        for fail in range(1,6):
            with self.subTest(fail=fail):
                if self.trace.exists():self.trace.unlink()  # only this test's trace
                r=self.run_helper(fail=fail);self.assertNotEqual(r.returncode,0)
                rows=self.records();self.assertEqual(len(rows),fail)
                child=Path(rows[-1]['directory'])
                self.assertEqual(child.parent,self.parent)
                self.assertEqual((child/'ceil.0.0').read_text(),'stub payload '+str(fail))
                self.assertIn('retained run directory: '+str(child),r.stderr)
                self.assert_sentinels()

    def test_unexpected_child_file_is_preserved_not_recursively_removed(self):
        r=self.run_helper(extra=True);self.assertNotEqual(r.returncode,0)
        child=Path(self.records()[-1]['directory'])
        self.assertEqual((child/'keep-evidence').read_text(),'do not delete')
        self.assert_sentinels()

    def test_missing_parent_refused_before_fio(self):
        missing=self.root/'missing'
        r=self.run_helper(parent=missing);self.assertNotEqual(r.returncode,0)
        self.assertFalse(missing.exists());self.assertFalse(self.trace.exists())
        self.assertEqual(self.snapshot(),self.before)

if __name__=='__main__':unittest.main()
