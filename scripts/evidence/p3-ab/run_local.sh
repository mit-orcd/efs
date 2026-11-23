#!/bin/sh
# Run from repository root. Temporary C/binaries auto-delete; no daemon/mount.
set -eu
for pass in 1 2 3; do
  python3 scripts/evidence/p3-ab/startup_phases.py
done
for name in get_pair_budget get_pair_readiness put_reply_deadline conn_checkout_budget put_tcp_frame get_pool_budget get_pool_startup read_recorded_nodes; do
  python3 "tests/test_${name}.py"
done
