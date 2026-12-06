#!/usr/bin/env python3
"""A1-A4 view of create_saturation.py runs: summarize3.py N... (reads $TMPDIR/step2-N.jsonl)."""
import json, os, sys
for n in sys.argv[1:]:
    for line in open(f"{os.environ['TMPDIR']}/step2-{n}.jsonl"):
        d = json.loads(line)
        if 'shape' not in d:
            print(f"run {n} quota={d['quota']} env={d['env']}"); continue
        pc = {m: (v['written_degraded'], v['other_failure_lines']) for m, v in d['packer_counts'].items()}
        sn = d.get('snapshot')
        print(f"  {d['shape']} {d['files_per_s']}/s files={sum(d['per_second'])} close_max_ms={d['latency']['close']['max_ms']} "
              f"zero_s={sum(1 for x in d['per_second'][:-1] if x == 0)} errors={d['errors']} samples={d['error_samples']} "
              f"live_MiB={d['live_file_bytes'] >> 20} degraded/other={pc} stall_at={sn and sn['at_s']} "
              f"used_MiB_at_stall={sn and [u >> 20 for u in sn['used_bytes']]}")
        for m, v in d['packer_counts'].items():
            for l in v['other_lines']:
                print('     other', m, l)
            if sn:
                print('     ', m, v['segments_last'])
