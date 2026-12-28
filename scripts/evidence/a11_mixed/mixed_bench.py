#!/usr/bin/env python3
"""Separate the 4 KiB suffix timing in same-open-file mixed-size writes."""
import hashlib
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from bench import GIB, payload, snapshot

PREFIX = 1 << 20
PREFIX_WRITE = 100 << 10
SUFFIX_WRITE = 4096


def write_pattern(fd, block, length):
    calls = 0
    for offset in range(0, length, len(block)):
        view = memoryview(block)[:min(len(block), length - offset)]
        while view:
            count = os.write(fd, view)
            if count <= 0:
                raise OSError("write made no progress")
            calls += 1
            view = view[count:]
    return calls


def mixed_write(args, mount, tag, writers, log, env):
    prefix_ready = threading.Barrier(writers + 1)
    suffix_start = threading.Barrier(writers + 1)
    names = [f"{tag}-{index}" for index in range(writers)]

    def writer(index):
        fd = os.open(mount / names[index], os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            inode = os.fstat(fd).st_ino
            prefix_calls = write_pattern(fd, payload(PREFIX_WRITE, index), PREFIX)
            prefix_ready.wait(timeout=90)
            suffix_start.wait(timeout=180)
            calls = write_pattern(fd, payload(SUFFIX_WRITE, index), GIB)
            before_fsync = time.monotonic_ns()
            os.fsync(fd)
            fsync_ns = time.monotonic_ns() - before_fsync
        except BaseException:
            prefix_ready.abort()
            suffix_start.abort()
            raise
        finally:
            os.close(fd)
        return dict(inode=inode, prefix_calls=prefix_calls, write_calls=calls,
                    fsync_ns=fsync_ns, end_ns=time.monotonic_ns())

    with ThreadPoolExecutor(writers) as pool:
        jobs = [pool.submit(writer, index) for index in range(writers)]
        try:
            prefix_ready.wait(timeout=90)
            before = snapshot(args.mgmt, args.endpoints, env)
            log_boundary = log.stat().st_size
            start = time.monotonic_ns()
            suffix_start.wait(timeout=180)
        except BaseException:
            suffix_start.abort()
            raise
        samples = [job.result() for job in jobs]
    elapsed = max(row["end_ns"] for row in samples) - start
    return names, samples, elapsed, before, log_boundary


def expected_digest(index):
    digest = hashlib.sha256()
    for size, length in ((PREFIX_WRITE,PREFIX),(SUFFIX_WRITE,GIB)):
        block = payload(size, index)
        complete, tail = divmod(length, size)
        for _ in range(complete):
            digest.update(block)
        digest.update(block[:tail])
    return digest.hexdigest()


def suffix_counts(full_log, suffix_log):
    early = re.compile(r"A11_EARLY ino=(\d+) chunk=(\d+)")
    qual = re.compile(r"A11_QUAL ino=(\d+) chunk=(\d+)")
    suffix_chunk = PREFIX // (128 << 10)
    return {
        "suffix_early_claims": sum(int(chunk) >= suffix_chunk for _, chunk in early.findall(full_log)),
        "prefix_early_claims": sum(int(chunk) < suffix_chunk for _, chunk in early.findall(full_log)),
        "suffix_qualifications": len({(ino, chunk) for ino, chunk in qual.findall(full_log)
                                      if int(chunk) >= suffix_chunk}),
        "record_reports": suffix_log.count("A11_REPORT "),
        "report_records": sum(map(int, re.findall(r"A11_REPORT records=(\d+)", suffix_log))),
    }
