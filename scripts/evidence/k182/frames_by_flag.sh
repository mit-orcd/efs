#!/bin/sh
# usage, from the tree root: sh scripts/evidence/k182/frames_by_flag.sh COMPILER [MARCH]
# rename_at and cmd_status frames with the project CFLAGS plus one hardening flag at a time.
set -eu
w=$(mktemp -d); trap 'rm -f "$w"/cc; rmdir "$w"' EXIT
one() {
    printf '#!/bin/sh\nexec %s "$@" %s\n' "$cc" "$2" > "$w/cc"; chmod +x "$w/cc"
    out=$(CC="$w/cc" python3 tests/test_txn_stack_frames.py --print)
    printf '%s %s rename_at=%s cmd_status=%s\n' "$cc" "$1" \
        "$(echo "$out" | awk '$2=="server_raft_host_rename_at"{print $3}')" \
        "$(echo "$out" | awk '$2=="cmd_status"{print $3}')"
}
cc=$1
one none ""
one protector "-fstack-protector-strong"
one clash "-fstack-clash-protection"
one cf-protection "-fcf-protection=full"
one fortify3 "-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3"
if [ -n "${2:-}" ]; then
    one march "-march=$2 -mtune=$2"
    one march+protector "-march=$2 -mtune=$2 -fstack-protector-strong"
fi
