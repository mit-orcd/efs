"""K213. The default K122 gate keeps all rounds and the data checks, and reports latency."""
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import patch

wrapper = Path(__file__).with_name('test_k122_same_chunk.py')


def invoke(result):
    with patch.object(sys, 'argv', [str(wrapper)]), patch.object(subprocess, 'run') as child:
        child.return_value.returncode = result
        try:
            runpy.run_path(str(wrapper), run_name='__main__')
        except SystemExit as done:
            assert done.code == result, done.code
        else:
            raise AssertionError('lost driver verdict')
        child.assert_called_once()
        return child.call_args.args[0]


# Driver failures (short writes, missing rounds, bad image or replicas) still fail.
success = invoke(0)
assert invoke(1) == success
print('whole driver:', *success[2:])
assert Path(success[1]).name == 'same_chunk_writers.py'
assert success[2:] == ['4', 'whole', '0', '--count', '250', '--check']
