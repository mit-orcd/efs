#!/bin/bash
# K234 address netem on lo, test code only (needs passwordless sudo tc). Needs D186 (efs4 only) or a new yes from the user;
# run by hand, never from test-long (test-long may not change network rules).
#   addr_netem.sh up      prio qdisc on lo, four bands, priomap sends everything to band 1:1 (no delay);
#                         u32 filters send ip src 127.0.0.9 and ip dst 127.0.0.9 to band 1:4 (flowid 1:4)
#   addr_netem.sh down    removes the whole root qdisc of lo (back to the default: noqueue, filters gone)
#   addr_netem.sh show    prints the lo qdisc tree with counters
# The netem class is added at the unmount by the driver (many_files.py, K234_ADDR=1) through `class SPEC` and
# removed by `classdown`; these are the only tc calls K234 makes (efs4 only, D186).
set -u
case "$1" in up|class)  # what changes the network; removing and showing stay possible
    if [ "$(hostname -s)" != efs4 ] || [ "${K234_NEW_YES:-}" != 1 ]; then
        echo "addr_netem.sh: refused: efs4 only, and D186 is used up: ask the user, then set K234_NEW_YES=1" >&2
        exit 3
    fi ;;
esac
case "$1" in
  up)
    sudo -n tc qdisc add dev lo root handle 1: prio bands 4 priomap 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 || exit 1
    sudo -n tc filter add dev lo parent 1: protocol ip prio 1 u32 match ip src 127.0.0.9/32 flowid 1:4 || exit 1
    sudo -n tc filter add dev lo parent 1: protocol ip prio 1 u32 match ip dst 127.0.0.9/32 flowid 1:4 || exit 1
    ;;
  class)  # netem on the 1:4 class only, e.g. `addr_netem.sh class delay 10ms` or `class loss 1%`
    shift
    sudo -n tc qdisc replace dev lo parent 1:4 handle 40: netem "$@" || exit 1
    ;;
  classdown)
    sudo -n tc qdisc del dev lo parent 1:4 handle 40: 2>/dev/null
    ;;
  down)
    sudo -n tc qdisc del dev lo root 2>/dev/null
    ;;
  show)
    sudo -n tc qdisc show dev lo
    ;;
  stats)  # read only, efs4 (tech lead, D186): the netem class drop counter, before classdown
    sudo -n tc -s qdisc show dev lo; sudo -n tc -s class show dev lo; sudo -n tc filter show dev lo
    ;;
  *) echo "usage: addr_netem.sh up|class SPEC...|classdown|down|show|stats" >&2; exit 2 ;;
esac
