#!/usr/bin/env python3
"""K205: utimens() succeeds when the leader that holds its forwarded PREPARE stops.

The pair of tests/test_k205_prepare_stopped.py, case stopped-utimens of scripts/evidence/k205/forced_prepare.py: member
3, which leads group 2, holds the PREPARE batch member 2 forwards to it and gets SIGSTOP until the call has returned.
PASS: utimens() returns 0, a new mount reads the new time, and member 2 cut the forwarded batch. Without the resend the
call waits the forward's 30 s. EFS_K205_PORTS=lo-hi bounds the listeners.
"""
import sys
from test_k205_prepare_stopped import main

if __name__ == '__main__':
    sys.exit(main('stopped-utimens', 'utimens() succeeded'))
