"""Compile the production tx diagnostics loop with one synthetic batch."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


class SenderObservation(unittest.TestCase):
    def test_eight_frames_acknowledged_in_one_800us_batch(self):
        source = Path(__file__).resolve().parents[1] / "src/server/raft_host.c"
        text = source.read_text()
        tx = text.split("struct host_tx_obs {", 1)[1].split("};", 1)[0]
        render = text.split("static void host_obs_render(", 1)[1]
        render = render.split("    if (__atomic_load_n(&h->obs_pub_units", 1)[0]
        batch_count = ".st_batches = 1," if "st_batches" in tx else ""
        program = f"""
#include <stdint.h>
#include <stdio.h>
#define EFS_RAFT_MAX_PEERS 1
struct host_tx_obs {{{tx}}};
struct host_periodic {{ struct host_tx_obs tx[EFS_RAFT_MAX_PEERS]; }};
static void host_obs_render({render}
    (void)any;
}}
int main(void) {{
    const struct host_periodic obs = {{ .tx = {{{{
        .peer = 2, .st_enq = 8, .st_sent = 8, .st_rtt_us = 800, {batch_count}
    }}}} }};
    host_obs_render(stdout, &obs);
    return 0;
}}
"""
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "sender-obs"
            subprocess.run(
                [*shlex.split(os.environ.get("CC", "cc")), "-std=c99",
                 "-Wall", "-Wextra", "-Werror", "-x", "c", "-", "-o", str(binary)],
                input=program, text=True, check=True,
            )
            output = subprocess.check_output([str(binary)], text=True)
        self.assertNotIn("rtt_avg=", output)
        self.assertIn("batch_avg=800us", output)
        self.assertIn("frames_per_batch=8.00", output)


if __name__ == "__main__":
    unittest.main()
