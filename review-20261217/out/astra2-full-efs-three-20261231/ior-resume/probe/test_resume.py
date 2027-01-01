"""Tests of the injected collector and analyzer. Run python3 -B test_resume.py."""
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

import analyze
import resume

# Deterministic timelines. Four producers return in parallel with one
# synchronous and 100 asynchronous tickets apiece, split across groups 0/2.
HARNESS = r"""
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define ADMIT_GROUPS 4u
#define RETURN_NS 4
struct efs_put_async {
    uint64_t rp_enter, rp_locked, rp_ready, rp_taken;
    unsigned rp_depth, rp_busy, rp_redirect;
};
static unsigned count[4];
static uint64_t sums[4];
static __thread uint64_t end_ns;
static uint64_t admit_now(void) { return end_ns; }
static void admit_count(unsigned g, int key, uint64_t elapsed)
{
    assert(key == RETURN_NS);
    __atomic_fetch_add(count+g, 1, __ATOMIC_RELAXED);
    __atomic_fetch_add(sums+g, elapsed, __ATOMIC_RELAXED);
}
""" + resume.PROBE + r"""
static void *produce(void *arg)
{
    unsigned g = (uintptr_t)arg % 2 * 2;
    end_ns = 90;
    rp_return(g, 10, NULL);
    for (unsigned i = 1; i <= 100; ++i) {
        struct efs_put_async a = {11, 13, 16, 16+i, i%4, (i/4)%2, i%2};
        end_ns = 20+i;
        rp_return(g, 10, &a);
    }
    return NULL;
}
int main(int argc, char **argv)
{
    assert(argc == 2);
    unsigned parked = 0;
    if (!strcmp(argv[1], "both")) {
        pthread_t t[4];
        for (uintptr_t i=0; i<4; ++i) assert(!pthread_create(t+i, NULL, produce, (void *)i));
        for (unsigned i=0; i<4; ++i) assert(!pthread_join(t[i], NULL));
        parked = 400;
    } else if (!strcmp(argv[1], "sync")) {
        end_ns = 12345678901ull;
        rp_return(0, 1, NULL);
    } else if (!strcmp(argv[1], "order")) {
        struct efs_put_async a = {11, 12, 15, 13, 0, 0, 0};
        end_ns = 20;
        rp_return(0, 10, &a);
        parked = 1;
    } else if (!strcmp(argv[1], "overflow")) {
        end_ns = 20;
        for (unsigned i = 0; i <= RP_CAP; ++i) rp_return(0, 10, NULL);
    } else assert(!strcmp(argv[1], "empty"));
    for (unsigned i=0; i<4; ++i)
        if (count[i])
            fprintf(stderr, "2027-01-01Z ADMIT_SPLIT %u %u 4 2 5 %llu 0 0 0 0 0 0 0 0\n",
                    i, count[i], (unsigned long long)sums[i]);
    rp_report();
    fprintf(stderr, "T1_POOL parked=%u fallback=2 inline=2 high=4 left=0\n", parked);
}
"""


class TestResume(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.exe = Path(cls.directory.name) / "test_resume"
        cc = shlex.split(os.environ.get("CC", "cc"))
        subprocess.run(cc + ["-x", "c", "-O2", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                             "-pthread", "-", "-o", str(cls.exe)], input=HARNESS, text=True, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def log(self, mode):
        return subprocess.run([self.exe, mode], capture_output=True, text=True, check=True).stderr

    def test_concurrent(self):
        data = analyze.parse(self.log("both").splitlines())
        self.assertEqual((data["tickets"], data["return_ns"]), (404, 24520))
        self.assertEqual(data["groups"][2], dict(n=202, sum=12260, **{"async": 200}))
        stages = data["stages"]
        self.assertEqual(stages["ready"], dict(n=400, sum=20200, mean=50.5, p50=50, p95=95, p99=99, max=100))
        self.assertEqual([stages[k]["mean"] for k in analyze.PARTS], [1, 2, 3, 50.5, 4])
        self.assertEqual([stages[k]["n"] for k in analyze.BINS], [48, 52, 100, 200])
        self.assertEqual(stages["ready_redirect"]["n"], 200)

    def test_sync_and_empty(self):
        self.assertEqual(analyze.parse(self.log("empty").splitlines())["stages"], {})
        stages = analyze.parse(self.log("sync").splitlines())["stages"]
        self.assertEqual(stages["sync"]["sum"], 12345678900)

    def test_bad_samples(self):
        for run in ("order", "overflow"):
            with self.assertRaisesRegex(ValueError, "lost samples"):
                analyze.parse(self.log(run).splitlines())

    def test_corruption(self):
        log = self.log("both")
        for before, after in [("left=0", "left=1"), ("parked=400", "parked=39"),
                              ("ADMIT_SPLIT 0 202", "ADMIT_SPLIT 0 201"), ("mean=50.500", "mean=0")]:
            self.assertIn(before, log)
            with self.assertRaises(ValueError):
                analyze.parse(log.replace(before, after).splitlines())
        for omit in ("stage=pickup", "stage=ready_home", "stage=ready_one", "group=2", "samples="):
            with self.assertRaises(ValueError):
                analyze.parse(line for line in log.splitlines() if omit not in line)


if __name__ == "__main__":
    unittest.main()
