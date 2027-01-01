"""K408. Compile the real Linux wait and its condition initializer with a stepped wall clock."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]


def function(src, signature):
    begin = src.index(signature)
    return src[begin:src.index('\n}', begin) + 2] + '\n'


def run(source, declarations, body, count):
    # Include all condition constructors from this translation unit. A static
    # initializer (no constructor) uses the default clock in k408_fake_clock.h.
    init = ''.join(function(source, m.group()) for m in re.finditer(
        r'__attribute__\(\(constructor\)\) static void \w+\(void\)', source))
    code = r"""
#include <pthread.h>
#include <time.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
/* The Linux branch on both test platforms. No real timed wait or clock change. */
#ifdef __APPLE__
#define pthread_condattr_setclock(a,c) ((void)(a),(void)(c),0)
#undef __APPLE__
#endif
static int k408_now(clockid_t clock, struct timespec *t)
{
    t->tv_sec = clock == CLOCK_MONOTONIC ? 10 : 10000;
    t->tv_nsec = 999500000;
    return 0;
}
#define clock_gettime k408_now
#include "k408_fake_clock.h"
#undef pthread_condattr_setclock
#define pthread_condattr_setclock k408_setclock
#define pthread_cond_init k408_cond_init
#include "efs/condclock.h"
static int expected, seen, bad;
static int observe(pthread_cond_t *cv, pthread_mutex_t *mu, const struct timespec *end)
{
    (void)mu;
    long long forward = k408_remaining_ms(cv, end, 600000);
    long long backward = k408_remaining_ms(cv, end, -600000);
    printf("bound=%d ms forward=%lld backward=%lld\n", expected,
           forward < 0 ? 0 : forward, backward);
    bad |= forward != expected || backward != expected;
    seen++;
    return ETIMEDOUT;
}
#define pthread_cond_timedwait observe
""" + declarations + '\n' + init + body + f"""
int main(void)
{{
    exercise();
    return bad || seen != {count};
}}
"""
    with tempfile.TemporaryDirectory() as d:
        exe = str(Path(d) / 'wait')
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                       ['-pthread', '-std=gnu11', '-Itests', '-Iinclude', '-x', 'c', '-', '-o', exe],
                       cwd=root, input=code, text=True, check=True)
        raise SystemExit(subprocess.run(wrap() + [exe]).returncode)
