#!/usr/bin/env python3
"""K507: efs-mgmt and efsd of different builds refuse each other, and each says what to do. Sliced from the sources:
the client's check of a server's declaration reply, the server's check of a declaration and its refusal line, and
efs-mgmt's status probe meeting a reply of another size (same protocol number, another build)."""
import pathlib, subprocess, sys, tempfile
from sanitize_env import cflags  # a sanitized libefs.a needs the flags here too

root = pathlib.Path(__file__).resolve().parent.parent
proto = (root / 'src/common/protocol.c').read_text()
mgmt = (root / 'src/mgmt/efs_mgmt.c').read_text()


def cut(text, head):
    i = text.index(head)
    return text[i:text.index('\n}\n', i) + 3]


code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include <assert.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
/* the headers declare these; the stubs take other names */
#define efs_telemetry_log st_log
#define efs_connect_tcp st_connect_tcp
#define efs_set_recv_timeout st_recv_timeout
#define efs_set_send_timeout st_send_timeout
#define efs_fd_declare st_declare
#define efs_send_msg st_send
#define efs_recv_msg st_recv
static char said[1024];
static void efs_telemetry_log(int level, const char *f, ...)
{
    va_list ap; (void)level; va_start(ap, f); vsnprintf(said, sizeof(said), f, ap); va_end(ap);
}
static const char *peer_name(int fd, char *who) { (void)fd; strcpy(who, "n1:1"); return who; }
static uint64_t mounted(void) { return 0; }
static uint64_t member_cluster;
static _Thread_local uint32_t refused_version;
static uint32_t answered;
static int efs_connect_tcp(const char *h, uint16_t p) { (void)h; (void)p; return dup(0); }
static void efs_set_recv_timeout(int fd, int ms) { (void)fd; (void)ms; }
static void efs_set_send_timeout(int fd, int ms) { (void)fd; (void)ms; }
static int efs_fd_declare(int fd) { (void)fd; return EFS_OK; }
static int efs_send_msg(int fd, uint8_t t, const void *p, uint32_t n) { (void)fd; (void)t; (void)p; (void)n; return 0; }
static int efs_recv_msg(int fd, uint8_t *t, void **p, uint32_t *n)
{
    (void)fd; *t = 2; *p = calloc(1, answered); *n = answered; return 0;
}
#define EFS_STATUS_PROBE_MS 1000
''' + cut(proto, 'static int declare_check(') + cut(proto, 'int efs_client_hello_check(') \
    + cut(proto, 'static void gate_refuse_log(') + cut(mgmt, 'static int reply_size_ok(') \
    + cut(mgmt, 'static int probe_node_rpc(') + r'''
int main(void)
{
    /* efs-mgmt meets an efsd of the next protocol number */
    struct efs_msg_client_hello_reply r = {EFS_ERR_PROTO, EFS_PROTOCOL_VERSION + 1, 0};
    assert(declare_check(0, 0, EFS_MSG_CLIENT_HELLO_REPLY, &r, sizeof(r)) == EFS_ERR_PROTO);
    printf("client: %s", said);
    assert(strstr(said, "refused the server") && strstr(said, "upgrade this"));
    /* efsd meets an efs-mgmt of the next protocol number */
    struct efs_msg_client_hello h = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION + 1, 0, 0};
    assert(efs_client_hello_check(&h, sizeof(h)) == EFS_ERR_PROTO);
    gate_refuse_log(0, "declaration of protocol", h.version);
    printf("server: %s", said);
    assert(strstr(said, "refused declaration of protocol") && strstr(said, "install the same build on both ends"));
    /* same number, another build: the longer (or shorter) reply is named with both sizes */
    char out[100];
    answered = 180;
    assert(!probe_node_rpc("n1", 1, 1, 2, out, sizeof(out)));
    answered = sizeof(out);
    assert(probe_node_rpc("n1", 1, 1, 2, out, sizeof(out)));
    puts("K507-mixed PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k507-mixed-') as d:
    d = pathlib.Path(d)
    (d / 't.c').write_text(code)
    subprocess.run(['cc', *cflags(), '-std=gnu11', '-Wall', '-Wno-unused-function', f'-I{root}/include', str(d / 't.c'), '-o',
                    str(d / 't')], check=True, timeout=120)
    p = subprocess.run([str(d / 't')], capture_output=True, text=True, timeout=60)
    sys.stdout.write(p.stdout + p.stderr)
    assert p.returncode == 0 and 'answered 180 bytes where this efs-mgmt expects 100' in p.stderr
