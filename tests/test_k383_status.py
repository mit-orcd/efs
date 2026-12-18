"""Compile the ordinary status member display with inert management calls."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / 'src/mgmt/efs_mgmt.c').read_text()


def section(start, end):
    i = SOURCE.index(start)
    return SOURCE[i:SOURCE.index(end, i)]


STUB = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "efs/protocol.h"
static int id, connects, requests, closes, timeouts;
static int connect_stub(const char *host, uint16_t port) {
    assert(!strcmp(host, "member") && port == 4000 + id);
    connects++;
    return id == 1 ? -1 : 9;
}
static void timeout_stub(int fd, int ms) {
    assert(fd == 9 && ms == 2000);
    timeouts++;
}
static void close_stub(int fd) { assert(fd == 9); closes++; }
#define efs_connect_declared connect_stub
#define efs_set_recv_timeout timeout_stub
#define efs_set_send_timeout timeout_stub
#define close close_stub
static int send_recv(int fd, uint8_t msg, const void *data, uint32_t n,
                     uint8_t *type, void **reply, uint32_t *len) {
    assert(fd == 9 && msg == EFS_MSG_SYNC_STATS && data == NULL && n == 0);
    requests++;
    if (id == 2) return -1;
    struct efs_msg_sync_stats_reply *r = calloc(1, sizeof(*r));
    assert(r);
    *reply = r;
    *type = id == 3 ? EFS_MSG_SYNC_STATS : EFS_MSG_SYNC_STATS_REPLY;
    *len = sizeof(*r) - (id == 4);
    r->recovery.state = id == 5 ? 99u : id >= 6 ? (unsigned)id - 6u : EFS_RECOVERY_VERIFIED;
    r->recovery.incarnation = 100 + id;
    r->recovery.forward_failures = 200 + id;
    if (id == 7 || id == 9) strcpy(r->recovery.reason, "waiting on peer");
    return 0;
}
'''


def transcript():
    # Exercise both the member header and the real decision to skip down nodes.
    code = STUB + section('#define EFS_STATUS_PROBE_MS', '\n') + '\n'
    code += section('static void format_bytes(', '/* Short STATUS probe')
    code += section('static void print_member_recovery(', 'static int cmd_status(')
    code += r'''
int main(void) {
    struct node { unsigned id, port; char addr[16]; unsigned quota, used; };
    struct members { struct node nodes[1]; } storage, *list = &storage;
    unsigned i = 0, npaths = 1, full_nodes = 0;
    char used_str[] = "0", quota_str[32];
    for (id = 0; id < 10; id++) {
        int up = id != 0;
        list->nodes[i] = (struct node){id, 4000 + id, "member", 0, 0};
'''
    code += section('        const char *reach = up', '        /* B5:')
    code += section('        if (up)\n            print_member_recovery', '        char paths[')
    code += r'''
    }
    assert(connects == 9 && requests == 8 && closes == 8 && timeouts == 16);
    (void)full_nodes;
    return 0;
}
'''
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / 'display'
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                        '-I', str(ROOT / 'include'), '-x', 'c', '-', '-o', str(exe)],
                       input=code, text=True, check=True)
        return subprocess.check_output([str(exe)], text=True)


class Status(unittest.TestCase):
    def test_member_reports(self):
        output = transcript()
        self.assertNotIn('recovery verified', output.lower())
        blocks = output.split('  node ')
        self.assertEqual(len(blocks), 11)
        expected = ['skipped (member down)', 'unavailable (connect)', 'unavailable (request)',
                    'invalid (type)', 'invalid (length)', 'invalid (state=99)', 'state=NONE forward_failures=206',
                    'state=RUNNING incarnation=107 forward_failures=207 waiting on peer store fenced (COMMIT refused)',
                    'state=VERIFIED incarnation=108 forward_failures=208',
                    'state=FAILED incarnation=109 forward_failures=209 waiting on peer store fenced (COMMIT refused)']
        for i, (block, message) in enumerate(zip(blocks[1:], expected)):
            with self.subTest(member=i):
                lines = block.splitlines()
                self.assertTrue(lines[0].startswith(f'{i}: member:{4000+i}  {"up" if i else "DOWN"}  '))
                self.assertEqual(lines[1:], ['      recovery ' + message])


if __name__ == '__main__':
    unittest.main()
