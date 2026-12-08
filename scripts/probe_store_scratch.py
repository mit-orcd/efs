#!/usr/bin/env python3
"""Check the filesystem operations needed to initialize a private EFS test store."""
import json
import os
from pathlib import Path
import sys
import tempfile


def probe(scratch):
    # storage_roots.c canonicalizes the store and fsyncs its physical ancestry
    # through / when publishing the root marker, even across mount boundaries.
    scratch = Path(scratch).resolve(strict=True)
    operation, path = 'create private directory', scratch
    try:
        with tempfile.TemporaryDirectory(prefix='efs-store-probe-', dir=scratch) as temp:
            directory = Path(temp)
            operation, path = 'write and fsync marker', directory / 'marker.tmp'
            with path.open('xb', buffering=0) as f:
                f.write(b'private store probe\n')
                os.fsync(f.fileno())
            operation = 'rename marker'
            path.rename(directory / 'marker')
            for path in (directory, *directory.parents):
                operation = 'open directory'
                fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    operation = 'fsync directory'
                    os.fsync(fd)
                finally:
                    os.close(fd)
            operation, path = 'clean up probe', directory
    except OSError as exc:
        return dict(scratch=str(scratch), operation=operation, path=str(path),
                    errno=exc.errno, error=str(exc))
    return dict(scratch=str(scratch), operation='complete')


if __name__ == '__main__':
    result = probe(sys.argv[1])
    print(json.dumps(result))
    sys.exit(77 if 'errno' in result else 0)
