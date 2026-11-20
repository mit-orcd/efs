"""Publish a complete write lease without exposing truncated JSON to readers."""
import json
import os
from pathlib import Path
import tempfile


def publish(path, lease):
    path = Path(path)
    # Serialize before touching disk; failure leaves the previous lease intact.
    payload = json.dumps(lease, allow_nan=False)
    fd, temporary = tempfile.mkstemp(prefix='.lease-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        try: os.unlink(temporary)
        except FileNotFoundError: pass

if __name__ == '__main__':
    import sys
    publish(sys.argv[1], json.load(sys.stdin))
