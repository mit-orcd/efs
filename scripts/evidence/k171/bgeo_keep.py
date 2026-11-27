# test_b_geometry with its final rmtree disabled, so the client logs survive the
# run. Run from the source root.
import os, runpy, shutil, sys
shutil.rmtree = lambda *a, **k: None
sys.path.insert(0, os.path.abspath('tests'))
sys.argv = ['tests/test_b_geometry.py']
runpy.run_path('tests/test_b_geometry.py', run_name='__main__')
