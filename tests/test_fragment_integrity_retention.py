#!/usr/bin/env python3
"""A failed F4 fixture keeps closed daemon-log bytes before deleting bulk."""
import importlib.util,json,os,tempfile
from pathlib import Path
from unittest.mock import patch
source=Path(__file__).parent/'live/fragment_integrity.py'
spec=importlib.util.spec_from_file_location('f4_gate',source)
gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate)
with tempfile.TemporaryDirectory(prefix='f4-retention-regression-') as temp:
    root=Path(temp);evidence=root/'evidence'
    with patch.dict(os.environ,{'EFS_INTEGRITY_EVIDENCE_DIR':str(evidence)}):
        try:
            with gate.fixture_work() as work:
                work=Path(work);(work/'n1.log').write_bytes(b'original failure\n')
                (work/'payload').write_bytes(b'bulk')
                raise RuntimeError('original assertion')
        except RuntimeError as error:
            assert str(error)=='original assertion'
        else:raise AssertionError('failure was swallowed')
    assert not work.exists()
    kept=list(evidence.glob('efs-integrity-logs-*'));assert len(kept)==1
    assert (kept[0]/'n1.log').read_bytes()==b'original failure\n'
    assert json.loads((kept[0]/'manifest.json').read_text())['failed'] is True
    assert not (kept[0]/'payload').exists()
print('F4 failed-fixture text retention before bulk deletion: PASS')
