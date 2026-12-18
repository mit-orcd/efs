#!/usr/bin/env python3
"""Modify only a private client build for protection and scheduling measurements."""
import argparse
from pathlib import Path


def patch(text, old, new, count=1):
    if text.count(old) != count:
        raise ValueError(f"expected {count} source sites: {old}")
    return text.replace(old, new)


def largest(text):
    text = patch(text, "    uint8_t reclaim_range; /* an ordinary patch completed this range */",
                 "    uint8_t reclaim_range; /* an ordinary patch completed this range */\n"
                 "    uint8_t has_16k_piece; /* measurement: maximum inserted piece meets cutoff */")
    text = patch(text, "        e->reclaim_range = 0;\n    }",
                 "        e->reclaim_range = 0;\n        e->has_16k_piece = 0;\n    }\n"
                 "    e->has_16k_piece |= len >= 16u * 1024u;")
    return patch(text, "int completed = !was_complete && dcache_complete_range(e);",
                 "int completed = e->has_16k_piece && !was_complete && dcache_complete_range(e);", 2)


def uncapped(text):
    old = "static void degraded_ack_log(efs_ino_t ino, uint32_t ci, uint64_t gen,"
    text = patch(text, old, """static uint64_t a11_degraded_acks;
static void __attribute__((destructor)) a11_dump_degraded_acks(void)
{
    fprintf(stderr, "A11_DEGRADED_TOTAL %llu\\n",
            (unsigned long long)__atomic_load_n(&a11_degraded_acks, __ATOMIC_RELAXED));
}

""" + old)
    return patch(text, "    static uint64_t sec, n, suppressed;",
                 "    static uint64_t sec, n, suppressed;\n"
                 "    __atomic_add_fetch(&a11_degraded_acks, 1, __ATOMIC_RELAXED);")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("variant", choices=("largest", "uncapped"))
    args = ap.parse_args()
    path = Path("src/client/write.c")
    method = largest if args.variant == "largest" else uncapped
    path.write_text(method(path.read_text()))


if __name__ == "__main__":
    main()
