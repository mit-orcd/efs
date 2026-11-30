"""Identity tests must not accept wrong credentials or unrelated errors."""
import importlib.util,json,subprocess,unittest,errno
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('identity',Path(__file__).parent/'posix/posix_identity.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class IdentityOracles(unittest.TestCase):
    def test_wrong_identity_is_not_permission_success(self):
        result=subprocess.CompletedProcess([],0,json.dumps({'uid':0,'euid':0,'gid':0,'errno':errno.EACCES}),'')
        with patch.object(m.subprocess,'run',return_value=result):
            with self.assertRaises(AssertionError):m.actor(m.B,'read','/owned/fixture')
    def test_io_errors_cannot_count_as_permission_denial(self):
        for e in (0,errno.EIO,errno.ENOENT,errno.ESTALE):
            with self.subTest(errno=e),self.assertRaises(AssertionError):m.denied({'errno':e})
        m.denied({'errno':errno.EACCES});m.denied({'errno':errno.EPERM})
    def test_success_requires_success(self):
        with self.assertRaises(AssertionError):m.ok({'errno':errno.EACCES})
        self.assertEqual(m.ok({'errno':0}),{'errno':0})
    def test_nosuid_requires_all_four_id_fields(self):
        def fake(*args,**kwargs):return {'errno':0,'exit':0,'stdout':f'{m.B} 0 {m.B} {m.B}\n'}
        with patch.object(m,'executable',return_value='/owned/probe'),patch.object(m.os,'chmod'),patch.object(m,'actor',side_effect=fake):
            with self.assertRaises(AssertionError):m.nosuid_prevents_setuid_setgid_transition('/owned','/helper')
if __name__=='__main__':unittest.main()
