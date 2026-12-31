import unittest

from live import parse_status, digest


class LiveChecks(unittest.TestCase):
    def test_status(self):
        text = """node 1 root=1 salt=20 groups=2
  formation_complete=0
  group 0 hosted=1 role=LEADER leader=0 term=9 commit=7 applied=7 voters=0x7 joint=0 retired=0
    peer 0 ack_age=0
    peer 1 ack_age=4
    peer 2 ack_age=-
  group 2 hosted=1 role=FOLLOWER leader=2 term=5 commit=6 applied=5 voters=0x7 joint=0 retired=0
"""
        leaders = {0: 1, 2: 3}
        rows = parse_status(text, 1, leaders)
        self.assertEqual(rows[0]['ack'], [4])
        self.assertEqual(rows[2]['applied'], 5)
        for old, new in [('group 2', 'different 2'), ('leader=2', 'leader=1'),
                         ('0x7', '0x5'), ('LEADER', 'FOLLOWER'), ('node 1', 'node 2'),
                         ('joint=0', 'joint=1'), ('retired=0', 'retired=1')]:
            with self.assertRaises(ValueError):
                parse_status(text.replace(old, new), 1, leaders)
        for msg in ('halted: io', 'resync=1', 'REFUSED'):
            with self.assertRaises(ValueError):
                parse_status(text + msg, 1, leaders)

    def test_complete_image(self):
        image = ('kvdigest group=2 applied=8 commit=8 keys=1\n'
                 'kind 2 count=1 digest=123456789abcdef0\n')
        self.assertEqual(digest(image, 2)[1][2][0], 1)
        for old, new in [('keys=1', 'keys=2'), ('applied=8', 'applied=7'),
                         ('group=2', 'group=0'), ('digest', 'omitted')]:
            with self.assertRaises(ValueError):
                digest(image.replace(old, new), 2)
