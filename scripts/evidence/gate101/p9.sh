#!/bin/bash
# Part 9 of the 1.0.1 gate: K475's take-over on distinct hosts with hardware RDMA (scripts/evidence/k475/takeover.sh).
# SESSION (or CLAUDE_CODE_HOST_SESSION_ID) names the holds. takeover.sh writes result.txt under gate101/<commit>/p9/<run>.
set -u
C=${1:?usage: p9.sh COMMIT}
exec bash "$(dirname "$0")/../k475/takeover.sh" "$C"
