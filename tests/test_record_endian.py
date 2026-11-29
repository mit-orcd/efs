#!/usr/bin/env python3
"""D3: one private codec implementation; exact bytes at every used width."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from sanitize_env import cflags, wrap

ROOT = Path(__file__).resolve().parents[1]
CONSUMERS = ('common/frag_record', 'common/packed_segment',
             'common/pack_ledger', 'meta/pack_mapping')


class RecordEndian(unittest.TestCase):
    def test_shared_consumers(self):
        for name in CONSUMERS:
            source = (ROOT / ('src/' + name + '.c')).read_text()
            with self.subTest(consumer=name):
                self.assertIn('record_endian.h"', source)
                self.assertNotRegex(source, r'\b(?:put|get)\s*\(')
                self.assertRegex(source, r'efs_record_(?:put|get)_be(?:16|32|64)\(')

    def test_exact_unaligned(self):
        source = r'''
#include "src/common/record_endian.h"
#include <assert.h>
#include <string.h>
int main(void) {
    const uint8_t bytes[] = {0x81,0x23,0x45,0x67,0x89,0xab,0xcd,0xef};
    uint8_t out[24];
'''
        for bits in (16, 32, 64):
            n = bits // 8
            value = int.from_bytes(bytes.fromhex('8123456789abcdef')[:n], 'big')
            source += f'''
    for (unsigned offset = 0; offset < 8; offset++) {{
        memset(out, 0xa5, sizeof(out));
        efs_record_put_be{bits}(out + offset, UINT{bits}_C(0x{value:x}));
        assert(!memcmp(out + offset, bytes, {n}));
        assert(efs_record_get_be{bits}(bytes) == UINT{bits}_C(0x{value:x}));
        assert(efs_record_get_be{bits}(out + offset) == UINT{bits}_C(0x{value:x}));
        for (unsigned i = 0; i < sizeof(out); i++)
            if (i < offset || i >= offset + {n}) assert(out[i] == 0xa5);
        efs_record_put_be{bits}(out + offset, 0);
        assert(!efs_record_get_be{bits}(out + offset));
        efs_record_put_be{bits}(out + offset, UINT{bits}_MAX);
        for (unsigned i = 0; i < {n}; i++) assert(out[offset + i] == 0xff);
        assert(efs_record_get_be{bits}(out + offset) == UINT{bits}_MAX);
    }}
'''
        source += r"""
    memset(out, 0xff, sizeof(out));
    /* Mapping sums decoded counters before assigning to a uint64_t. */
    assert(efs_record_get_be32(out) + efs_record_get_be32(out + 4) ==
           UINT64_C(8589934590));
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix='efs-record-endian-') as tmp:
            c = Path(tmp) / 'fixture.c'
            binary = Path(tmp) / 'fixture'
            c.write_text(source)
            subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                           ['-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT),
                            str(c), '-o', str(binary)], check=True)
            subprocess.run(wrap() + [str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
