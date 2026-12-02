#!/usr/bin/env python3
"""Execute the production worker: coalescing, failure retention, retry and join."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
s=csrc.module('efs_fuse')
a=s.index('/* One coalesced pressure wakeup,');b=s.index('/* utimens(mtime)',a)
code=r'''
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <assert.h>
#include <unistd.h>
#define EFS_OK 0
#define FUSE_PRESSURE_CONTENDED 1
typedef uint64_t efs_ino_t;
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static int skip_first=1,skipped;
static int pressure=1,calls,completed,release_call,result,owned=1,entered,active,peak;
/* The drain's wait scope: its record, and the cancel a stop sends it (progress.c's own rules are
 * test_k171_progress.py's). */
struct efs_progress {int cancelled;};
struct efs_wait_scope {struct efs_progress rec;};
static __thread struct efs_progress *scoped;
static void efs_wait_scope_enter(struct efs_wait_scope *s,uint64_t end) {assert(!end&&!scoped);s->rec.cancelled=0;scoped=&s->rec;}
static void efs_wait_scope_leave(struct efs_wait_scope *s) {assert(scoped==&s->rec);scoped=NULL;}
static struct efs_progress *efs_wait_record(void) {return scoped;}
static void efs_wait_cancel(struct efs_progress *r) {pthread_mutex_lock(&mu);r->cancelled=1;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&mu);}
static int efs_buf_should_drain(void) {pthread_mutex_lock(&mu);int p=pressure;pthread_mutex_unlock(&mu);return p;}
static efs_ino_t efs_dcache_pressure_ino(efs_ino_t after) {return after<42?42:skip_first&&after<43?43:0;}
static void efs_buf_drain_enter(void);
static void efs_buf_drain_leave(void) {entered--;}
static void efs_rdcache_trim(void) {}
static void efs_dcache_trim_metadata(void) {}
static int fuse_pressure_flush(efs_ino_t ino) {
assert(entered==1);if(skip_first && ino==42){skipped++;return FUSE_PRESSURE_CONTENDED;}
assert(ino==(skip_first?43:42));pthread_mutex_lock(&mu);
calls++;active++;if(active>peak)peak=active;pthread_cond_broadcast(&cv);
assert(scoped);
while(release_call<calls&&!scoped->cancelled)pthread_cond_wait(&cv,&mu);
int rc=scoped->cancelled?-13:result;if(!rc)owned=0;active--;completed++;pthread_cond_broadcast(&cv);
pthread_mutex_unlock(&mu);return rc;
}
'''+s[a:b]+r'''
static void wait_calls(int n) {pthread_mutex_lock(&mu);while(calls<n)pthread_cond_wait(&cv,&mu);pthread_mutex_unlock(&mu);}
static int stop_in_enter; /* the stop arrives before the drain has published its record */
static void efs_buf_drain_enter(void) {entered++;if(stop_in_enter){pthread_mutex_lock(&g_pressure.mu);g_pressure.stop=1;pthread_mutex_unlock(&g_pressure.mu);}}
static void wait_completed(int n) {pthread_mutex_lock(&mu);while(completed<n)pthread_cond_wait(&cv,&mu);pthread_mutex_unlock(&mu);}
static void complete(int n,int rc) {pthread_mutex_lock(&mu);result=rc;pressure=0;release_call=n;pthread_cond_broadcast(&cv);while(completed<n)pthread_cond_wait(&cv,&mu);pthread_mutex_unlock(&mu);}
int main(void) {
assert(fuse_pressure_kick());wait_calls(1);
for(int i=0;i<10000;i++)assert(fuse_pressure_kick());
pthread_mutex_lock(&g_pressure.mu);assert(g_pressure.pending==1);pthread_mutex_unlock(&g_pressure.mu);
complete(1,-13);pthread_mutex_lock(&mu);assert(owned && peak==1);pressure=1;pthread_mutex_unlock(&mu);
assert(fuse_pressure_kick());wait_calls(2);complete(2,0);
/* Stop joins even if a coalesced wake is still pending. No detached thread or
 * queued identity can access freed client state. New kicks must be refused. */
fuse_pressure_stop();assert(!fuse_pressure_kick());
assert(!entered && !owned && completed==2 && peak==1 && skipped);
/* K171: a stop during a drain that nothing ends: it cancels the drain's waits and joins. */
pthread_mutex_lock(&g_pressure.mu);g_pressure.stop=g_pressure.pending=0;pthread_mutex_unlock(&g_pressure.mu);
pthread_mutex_lock(&mu);pressure=1;owned=1;pthread_mutex_unlock(&mu);
assert(fuse_pressure_kick());wait_calls(3);
fuse_pressure_stop();assert(!entered && owned && completed==3 && peak==1 && !g_pressure.drain);
/* ... and a stop that comes before the drain has published its record cancels it too: it ends by itself. */
pthread_mutex_lock(&g_pressure.mu);g_pressure.stop=g_pressure.pending=0;pthread_mutex_unlock(&g_pressure.mu);
skip_first=0;stop_in_enter=1;assert(fuse_pressure_kick());wait_completed(4);
fuse_pressure_stop();assert(!entered && owned && peak==1);
puts("background pressure: bounded wakeup, no concurrent drains, failure retention/retry, shutdown join PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-pressure-background-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=30)
