"""Local-only lifecycle controls; no VM, mount or product build."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts/soak'))
import prepare_continuous as prep
import put_attribution as put
import continuous_coverage as coverage
import start_continuous as start
import fixture_archive as archive


def build():
    return dict(source='a'*40, probe=None, fault_scope='none; instrumentation-only',
                build_variant=put.VARIANT, build_command=['make', 'EFS_PUT_PHASE_DIAGNOSTICS=1'], compile_definitions={'EFS_PUT_PHASE_DIAGNOSTICS': 1},
                hashes={n: hashlib.sha256(n.encode()).hexdigest() for n in archive.BINARIES},
                reader=dict(source='a'*40, command=put.READER_COMMAND,
                            compiler='test cc', sha256=hashlib.sha256(b'\x7fELFreader').hexdigest()))


def manifest():
    m = prep.manifest(build(), 'mac-continuous-diagnostic-put-test',
                      '/data1/efs/evidence/build', diagnostic=put.MODE)
    m['start'] = 100
    return m


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.m = manifest()

    def test_build_mode_and_provenance_negative_controls(self):
        for field, value in [('fault_scope', 'none; normal binaries'), ('build_variant', 'normal'),
                             ('compile_definitions', {'EFS_PUT_PHASE_DIAGNOSTICS': 0}), ('probe', 'fault'), ('build_command', ['make'])]:
            b = build(); b[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                prep.manifest(b, self.m['identity'], '/data1/efs/evidence/build', diagnostic=put.MODE)
        for mode in (None, 'many-close', 'deep-phase-only'):
            with self.assertRaises(ValueError):
                prep.manifest(build(), self.m['identity'], '/data1/efs/evidence/build', diagnostic=mode)
        for field, value in [('source', 'b'*40), ('command', ['cc']), ('sha256', 'bad'), ('compiler', '')]:
            b = build(); b['reader'][field] = value
            with self.assertRaises(ValueError): put.validate_build(b)
        for field, value in [('source', 'b'*40), ('binaries', {})]:
            m = copy.deepcopy(self.m); m[field] = value
            with self.assertRaises(ValueError): put.validate_manifest(m)
        m = copy.deepcopy(self.m); m['diagnostic']['rounds'] = 2
        with self.assertRaises(ValueError): put.validate_manifest(m)
        m = copy.deepcopy(self.m); m.pop('diagnostic')
        with self.assertRaises(ValueError):
            coverage.step(self.root, m, 100, lambda *a: self.fail('mismatched mode ran'))
        normal = dict(build(), fault_scope='none; normal binaries')
        normal.pop('build_variant'); normal.pop('compile_definitions'); normal.pop('reader')
        m = prep.manifest(normal, 'mac-continuous-normal-test', '/data1/efs/evidence/build')
        self.assertNotIn('instrumentation_build', m)
        for h, names in m['units'].items():
            for n in names:
                cmd = start.command(dict(m, start=100), h, n)
                self.assertFalse(any('EFS_PUT_PHASE' in a for a in cmd))

    def test_only_selected_service_environment_and_unchanged_memory(self):
        for h, names in self.m['units'].items():
            for n in names:
                cmd = start.command(self.m, h, n)
                paths = [a for a in cmd if 'EFS_PUT_PHASE_PATH=' in a]
                self.assertEqual(len(paths), int((h, n) == ('efs1', 'client-b')))
                self.assertIn('MemoryMax='+('512M' if n == 'node' else '250M'), cmd)
                self.assertFalse(any('EFS_RPC_PROF' in a for a in cmd))

    def test_staging_native_reader_hash_and_all_harness_bytes(self):
        (self.root/'build.json').write_text(json.dumps(build()))
        stored = {}; calls = []
        def remote(host, cmd, data=None):
            calls.append(cmd)
            if ' cat ' in cmd:
                name = cmd.rsplit('/',1)[1]
                return b'\x7fELFreader' if name == put.READER else name.encode()
            if ' tee ' in cmd: stored[host, cmd.split(' tee ')[1].split()[0]] = data
            if cmd.startswith('sha256sum '): return hashlib.sha256(stored[host, cmd.split()[1]]).hexdigest().encode()
            return b''
        m = prep.prepare(self.root, self.m['identity'], '/data1/efs/evidence/build', remote,
                         lambda source, name: (source+name).encode(), diagnostic=put.MODE)
        for host in prep.HOSTS:
            for name in ('put_attribution.py', 'put_phase_snapshot.py', 'bin/put-phase-read'):
                self.assertEqual(hashlib.sha256(stored[host,m['remote_root']+'/'+name]).hexdigest(), m['harness_hashes'][name])
        self.assertFalse(any('systemd-run' in c for c in calls))
        self.assertEqual(m['instrumentation_build'], build())

    def test_one_full_ordered_round_boundaries_and_no_normal_observer(self):
        coverage.save(self.root/'lease.json', dict(allow_write=True, valid_until=10**12))
        events = []
        class Collector:
            def __init__(self, *args): pass
            def boundary(self, label): events.append(label); return True
            def result(self): return dict(boundaries=list(events), scope='process-lifetime')
        def runner(cmd, timeout=1200):
            events.append('suite')
            saved = json.loads((self.root/'coverage-00.json').read_text())
            self.assertEqual(saved['put_attribution']['boundaries'], ['before-round'])
            self.assertEqual(timeout, 1200)
            self.assertEqual(cmd[2:], [str(self.root/'mount-b'), '--suite','all','--jobs','1','--results',str(self.root/'coverage-current.tsv')])
            Path(cmd[-1]).write_text('# select\tdir_many_files\ndir_many_files\tFAIL\ttimeout after 75s\n# complete\n')
            return 1
        with patch.object(put, 'Collector', Collector):
            state = coverage.step(self.root, self.m, 100, runner)
            self.assertEqual(state['totals'], {'FAIL':1})
            self.assertEqual(events, ['before-round','suite','after-round'])
            self.assertEqual(coverage.step(self.root, self.m, 5000, runner)['state'], 'DRAINED')
        self.assertEqual(events.count('suite'),1)
        (self.root/'coverage-state.json').unlink()
        def normal_runner(cmd):
            self.assertEqual(cmd[2], str(self.root/'mount-a'))
            Path(cmd[-1]).write_text('# select\tok\nok\tPASS\t\n# complete\n'); return 0
        with patch.object(put, 'Collector', side_effect=AssertionError('normal mode observer')):
            self.assertEqual(coverage.step(self.root, dict(source='a'*40, start=100), 100, normal_runner)['totals'], {'PASS':1})

    def test_missing_preflight_snapshot_refuses_suite_and_timeout_retains_boundary(self):
        coverage.save(self.root/'lease.json', dict(allow_write=True, valid_until=10**12))
        with patch.object(put.Collector, 'boundary', return_value=False), patch.object(put.Collector, 'result', return_value={'boundaries':[]}):
            state = coverage.step(self.root, self.m, 100, lambda *a,**k: self.fail('suite ran'))
        self.assertEqual(state['state'], 'HALTED_HARNESS')
        (self.root/'coverage-state.json').unlink()
        with patch.object(put.Collector, 'boundary', return_value=True) as boundary:
            state = coverage.step(self.root, self.m, 100, lambda *a,**k: None)
            self.assertEqual([c.args[0] for c in boundary.call_args_list], ['before-round','after-round'])
        self.assertEqual(state['state'],'HALTED_TIMEOUT')

    def fake_process(self):
        proc = self.root/'proc'; p = proc/'123'; p.mkdir(parents=True)
        exe = self.root/'bin/efs-fuse'; exe.parent.mkdir(); exe.write_bytes(b'\x7fELFtest')
        self.m['binaries']['efs-fuse'] = put.digest(exe)
        (p/'exe').symlink_to(exe)
        (p/'stat').write_text('123 (efs fuse) '+' '.join(['S']+['0']*18+['42']))
        (p/'cmdline').write_bytes(b'\0'.join([str(exe).encode(), b'192.168.2.11:19433', str(self.root/'mount-b').encode(), b'-f',b'']))
        (p/'cgroup').write_text('0::/system.slice/'+self.m['units']['efs1']['client-b']+'\n')
        (p/'environ').write_bytes(b'EFS_PUT_PHASE_PATH='+str(self.root/put.MAP_NAME).encode()+b'\0')
        return proc,p

    def test_running_elf_pid_command_cgroup_and_environment(self):
        proc,p = self.fake_process()
        self.assertEqual(put.process_identity(self.root,self.m,123,proc)['start_ticks'],'42')
        for name, data in [('cmdline',b'wrong'),('cgroup',b'0::/foreign'),('environ',b'EFS_PUT_PHASE_PATH=/foreign')]:
            old=(p/name).read_bytes(); (p/name).write_bytes(data)
            with self.assertRaises(ValueError): put.process_identity(self.root,self.m,123,proc)
            (p/name).write_bytes(old)
        self.m['binaries']['efs-fuse']='0'*64
        with self.assertRaises(ValueError): put.process_identity(self.root,self.m,123,proc)

    def test_mapping_snapshot_pin_inflight_incomplete_and_caps(self):
        from put_phase_snapshot import SIZE
        raw=bytearray(SIZE);raw[48:56]=(123).to_bytes(8,sys.byteorder)
        path=self.root/put.MAP_NAME;path.write_bytes(raw);path.chmod(0o400)
        (self.root/'bin').mkdir(); (self.root/'bin'/put.READER).write_bytes(b'\x7fELFreader')
        collector=put.Collector(self.root,self.m)
        snap=dict(producer_start_ns=42, complete=False, quiescent=False,
                  skipped_rows=1, phases={'body':{'in_flight':2}})
        with patch.object(put.socket,'gethostname',return_value='efs1'), patch.object(put,'process_identity',return_value={'pid':123}), patch('put_phase_snapshot.read_snapshot',return_value=snap):
            self.assertTrue(collector.boundary('before-round'))
            changed=dict(snap,producer_start_ns=43)
            with patch('put_phase_snapshot.read_snapshot',return_value=changed):
                self.assertFalse(collector.boundary('after-round'))
        result=collector.result();self.assertFalse(result['boundaries'][0]['snapshot']['complete'])
        self.assertEqual(result['boundaries'][0]['snapshot']['phases']['body']['in_flight'],2)
        self.assertEqual(result['boundaries'][1]['status'],'unavailable')
        with self.assertRaises(ValueError): collector.boundary('after-round')
        collector.rows.append({'oversize':'x'*65536})
        with self.assertRaises(ValueError):collector.result()

    def test_mapping_prune_only_after_fresh_closure(self):
        hashes={}
        (self.root/'bin').mkdir()
        for name in archive.BINARIES:
            (self.root/'bin'/name).write_bytes(name.encode()); hashes[name]=hashlib.sha256(name.encode()).hexdigest()
        m=dict(self.m,remote_root=str(self.root),binaries=hashes)
        (self.root/'run.json').write_text(json.dumps(m))
        mapping=self.root/put.MAP_NAME; mapping.write_bytes(b'live')
        receipt=dict(closed=True,source=m['source'],remote_root=str(self.root),binaries=hashes)
        def live(): raise ValueError('producer live')
        with self.assertRaises(ValueError):archive.prune(self.root,m['source'],[],receipt,live)
        self.assertTrue(mapping.exists())
        answer=archive.prune(self.root,m['source'],[],receipt,lambda: {})
        self.assertIn(put.MAP_NAME,answer['removed']);self.assertFalse(mapping.exists())


if __name__ == '__main__': unittest.main()
