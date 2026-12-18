#!/usr/bin/env python3
"""Install trace-only event sites in a disposable client source tree."""
import argparse
from pathlib import Path


def replace_once(path, old, new, count=1):
    text = path.read_text()
    if text.count(old) != count:
        raise ValueError(f"{path}: expected {count} matches for {old!r}")
    path.write_text(text.replace(old, new))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("flavor", choices=("plain", "k365", "gate16", "largest"))
    args = ap.parse_args()
    write = Path("src/client/write.c")
    rpc = Path("src/client/inode_rpc.c")
    for marker in ("patch", "merge-fold"):
        target = f'        DTRACE(e, "{marker} off=%u len=%u", off, len);'
        replace_once(write, target,
            "        if (e->nrange == 1 && e->roff[0] == 0 &&\n"
            "            e->rlen[0] == e->len && len < e->len)\n"
            '            fprintf(stderr, "A11_PIECE ino=%llu chunk=%u piece=%u\\n",\n'
            "                    (unsigned long long)e->ino, e->ci, len);\n" + target)
    if args.flavor == "largest":
        target = "        int completed = e->has_16k_piece && !was_complete && dcache_complete_range(e);"
        replace_once(write, target, target + "\n"
            '        if (completed) fprintf(stderr, "A11_QUAL ino=%llu chunk=%u\\n",\n'
            "                               (unsigned long long)e->ino, e->ci);", 2)
    if args.flavor != "plain":
        target = "                        e->reclaim_claimed = 1;"
        replace_once(write, target,
            "                        if (is_full && e->reclaim_range &&\n"
            "                            dcache_complete_range(e))\n"
            '                            fprintf(stderr, "A11_EARLY ino=%llu chunk=%u dirty=%zu\\n",\n'
            "                                    (unsigned long long)e->ino, e->ci, (size_t)dirty);\n" + target)
    target = "    int rc = rpc_send_recv_dual(EFS_MSG_REPORT_CHUNKS, buf, wire_len,"
    replace_once(rpc, target,
        '    if (count) fprintf(stderr, "A11_REPORT records=%u bytes=%u\\n",\n'
        "                       (unsigned)count, (unsigned)wire_len);\n" + target)


if __name__ == "__main__":
    main()
