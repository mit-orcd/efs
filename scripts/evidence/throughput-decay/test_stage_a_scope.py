"""Adversarial scope guards, runnable without perf privileges or a live host."""
import struct
import unittest
from stage_a_perf import BASE, ScopeError, attr_bytes, decode_record

class ScopeTests(unittest.TestCase):
    def test_no_inherit_or_cpu_wide_attribute(self):
        for kind in ('context','writeback'):
            raw,_,flags=attr_bytes(kind,3)
            self.assertFalse(flags&(1<<1));self.assertFalse(flags&(1<<27))
            self.assertTrue(flags&(1<<4));self.assertEqual(len(raw),128)
    def test_cpu_wide_rejected(self):
        with self.assertRaises(ScopeError):decode_record(struct.pack('<IHH',15,0,8),{},4,3,{})
    def test_foreign_switch_rejected(self):
        events={1:dict(tid=4)}
        for pid,tid in [(99,4),(3,99)]:
            body=struct.pack('<IIQQIIQ',pid,tid,5,1,0,0,1)
            with self.assertRaises(ScopeError):decode_record(struct.pack('<IHH',14,0,48)+body,events,4,3,{})
    def test_owned_switch_accepted(self):
        body=struct.pack('<IIQQIIQ',3,4,5,1,0,0,1)
        row=decode_record(struct.pack('<IHH',14,1<<13,48)+body,{1:dict(tid=4)},4,3,{})
        self.assertTrue(row['out']);self.assertEqual(row['tid'],4)
    def test_unknown_record_rejected(self):
        with self.assertRaises(ScopeError):decode_record(struct.pack('<IHH',1,0,8),{},4,3,{})
    def test_corrupt_size_rejected(self):
        with self.assertRaises(ScopeError):decode_record(struct.pack('<IHH',14,0,48),{},4,3,{})

if __name__=='__main__':unittest.main()
