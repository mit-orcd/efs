#!/usr/bin/env python3
"""many_files_sum.py DIR: one row per case of a many_files.py series kept by run13-style names rR-FILES-rdN.out, with the
members' logs in the directory rR-FILES-rdN beside it (K190_LOGS). REPORT times are the ones members logged (REPORTs of
100 ms or more); unit_ms/file is their time in the transaction sets over their records divided by 3 chunks a file."""
import re
import sys
from pathlib import Path


def main():
    for out in sorted(Path(sys.argv[1]).glob('r*-rd*.out')):
        text = out.read_text(errors='replace')

        def one(pattern, default='-'):
            got = re.search(pattern, text)
            return got[1] if got else default
        logs = ''.join(p.read_text(errors='replace') for p in sorted(out.with_suffix('').glob('*.n?.log')))
        reports = [(int(n), int(t), int(u)) for n, t, u in
                   re.findall(r'report-phases nrec=(\d+) total_us=(\d+) .*?units_us=(\d+)', logs)]
        nrec, units = sum(r[0] for r in reports), sum(r[2] for r in reports)
        big = max(reports, key=lambda r: r[1], default=(0, 0, 0))
        aborts = re.findall(r'pub_unit_aborts=(\d+)', text)
        print(f"{out.stem}: drain_s={one(r' sync_s=([0-9.]+)')} "
              f"logged_reports={len(reports)} files_in_them={nrec // 3} largest_nrec={big[0]} "
              f"largest_ms={big[1] // 1000} its_units_ms={big[2] // 1000} "
              f"unit_ms_per_file={units / 1000 / (nrec / 3) if nrec else 0:.2f} "
              f"over8s={sum(r[1] >= 8_000_000 for r in reports)} sync_fail={one(r' sync-fail=([0-9]+)')} "
              f"budget_expired={one(r'budget-expired=([0-9]+)')} stale_rounds={one(r'stale-rounds=([0-9]+)')} "
              f"data_loss={one(r'data-loss=([0-9]+)')} readback={one(r' read=(.*?) sync-fail')} "
              f"txn_recover={one(r'txn-recover=([0-9]+)')} txn_sweep={one(r'txn-sweep=([0-9]+)')} "
              f"unit_aborts={'+'.join(aborts) or '-'}")
        reader = re.search(r'reader threads=.*', text)
        if reader:
            print(f'    {reader[0]}')


if __name__ == '__main__':
    main()
