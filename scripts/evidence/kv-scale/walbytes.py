#!/usr/bin/env python3
"""Bytes of log records in the WAL files given (reserved zeros and headers not counted): walbytes.py FILE..."""
import struct
import sys

total = 0
for path in sys.argv[1:]:
    with open(path, 'rb') as f:
        off = 20 if f.read(8) == b'EFSKVW01' else 0
        while True:
            f.seek(off)
            head = f.read(8)
            n = struct.unpack('<I', head[4:])[0] if len(head) == 8 else 0
            if not n or len(f.read(n)) != n:
                break
            off += 8 + n
            total += 8 + n
print('WALBYTES %d' % total)
