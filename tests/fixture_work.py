"""Keep the named fixture's logs and its store links for evidence runs."""
import contextlib
import os
import tempfile


def fixture_work(**options):
    if os.environ.get('EFS_TEST_KEEP_WORK') == '1':
        directory = tempfile.mkdtemp(**options)
        print('Retained fixture', directory, flush=True)
        return contextlib.nullcontext(directory)
    return tempfile.TemporaryDirectory(**options)
