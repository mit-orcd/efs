#!/usr/bin/env python3
"""Run scanner controls with the actual Linux openat2 entry guard."""
import unittest,sys,platform,os,errno
import test_disk_measure as tests
assert sys.platform=='linux' and platform.machine()=='x86_64'
real_open=tests.m.open_child
old_setup=tests.Tests.setUp
def setup(self):
 old_setup(self)
 self.open_patch.stop()
 self.local_open=real_open
 self.open_patch=tests.patch.object(tests.m,'open_child',real_open)
 self.open_patch.start();self.addCleanup(self.open_patch.stop)
tests.Tests.setUp=setup
suite=unittest.defaultTestLoader.loadTestsFromModule(tests)
r=unittest.TextTestRunner(verbosity=1).run(suite)
fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
try:
 try:real_open(fd,'proc',tests.m.O_PATH|os.O_NOFOLLOW)
 except OSError as e:assert e.errno==errno.EXDEV
 else:raise AssertionError('kernel failed to refuse mount crossing')
finally:os.close(fd)
print('Real openat2 deletion/reappearance/detached-parent controls and kernel EXDEV probe complete')
sys.exit(not r.wasSuccessful())
