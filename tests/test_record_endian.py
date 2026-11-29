#!/usr/bin/env python3
"""D3: shared byteorder primitives; exact bytes at every used width."""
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
                self.assertIn('efs/byteorder.h"', source)
                self.assertNotRegex(source, r'\b(?:put|get)\s*\(')
                self.assertRegex(source, r'efs_(?:store|load)_be(?:16|32|64)\(')

    def test_exact_unaligned(self):
        source = r'''
#include "efs/byteorder.h"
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
        efs_store_be{bits}(out + offset, UINT{bits}_C(0x{value:x}));
        assert(!memcmp(out + offset, bytes, {n}));
        assert(efs_load_be{bits}(bytes) == UINT{bits}_C(0x{value:x}));
        assert(efs_load_be{bits}(out + offset) == UINT{bits}_C(0x{value:x}));
        for (unsigned i = 0; i < sizeof(out); i++)
            if (i < offset || i >= offset + {n}) assert(out[i] == 0xa5);
        efs_store_be{bits}(out + offset, 0);
        assert(!efs_load_be{bits}(out + offset));
        efs_store_be{bits}(out + offset, UINT{bits}_MAX);
        for (unsigned i = 0; i < {n}; i++) assert(out[offset + i] == 0xff);
        assert(efs_load_be{bits}(out + offset) == UINT{bits}_MAX);
    }}
'''
        source += r"""
    return 0;
}
"""
        self.compile_run(source)

    def compile_run(self, source):
        with tempfile.TemporaryDirectory(prefix='efs-record-endian-') as tmp:
            c = Path(tmp) / 'fixture.c'
            binary = Path(tmp) / 'fixture'
            c.write_text(source)
            subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                           ['-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'include'),
                            str(c), '-o', str(binary)], check=True)
            subprocess.run(wrap() + [str(binary)], check=True)

    def test_abandon_counter_promotion(self):
        mapping = (ROOT / 'src/meta/pack_mapping.c').read_text()
        start = mapping.index('#define PO_LEDGER ')
        end = mapping.index('static int abandon_cb(', start)
        source = r'''
#include "efs/byteorder.h"
#include "efs/pack_mapping.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <string.h>
''' + mapping[start:end] + r'''
int main(void) {
    uint8_t value[PO_DEAD + 4] = {0};
    struct efs_opid me = {.client_uuid = {1}, .session_epoch = 7};
    struct abandon a = {.me = &me};
    memcpy(value, "EFSPMAP2", 8);
    memcpy(value + PO_LEDGER, "EFSLIFE2", 8);
    efs_store_be32(value + PO_PHASE, EFS_PACK_ACTIVE);
    /* Foreign owner: unsettled rows must reach the full validating decode. */
    efs_store_be32(value + PO_COUNT, 1);
    efs_store_be32(value + PO_LIVE, UINT32_MAX);
    efs_store_be32(value + PO_DEAD, 2);
    assert(abandon_maybe(&a, value, sizeof(value)) != 0);
    /* A genuinely settled ledger still takes the cheap skip. */
    efs_store_be32(value + PO_LIVE, 1);
    efs_store_be32(value + PO_DEAD, 0);
    assert(abandon_maybe(&a, value, sizeof(value)) == 0);
    return 0;
}
'''
        self.compile_run(source)


if __name__ == '__main__':
    unittest.main()
