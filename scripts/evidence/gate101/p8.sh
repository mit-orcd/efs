#!/bin/bash
# Part 8 of the 1.0.1 gate (1.0 and 1.0.1 refuse each other; opening; clean-up): owned by local_a5dcbd9c (the C1b session).
# It runs its own script on its own hosts; this file is only a placeholder so the gate's table has a row for it.
# Until that script is in the tree, the part is NOTRUN, never a pass.
. "$(dirname "$0")/common.sh"
body() {
    echo "part 8 belongs to local_a5dcbd9c: its script is not in this tree yet; run it from that session" > $D/notrun.txt
    return 3
}
gate_main p8 fcstor003 cluster 0 "1.0.1 gate part 8: owned by the C1b session (NOTRUN here)" body "$@"
