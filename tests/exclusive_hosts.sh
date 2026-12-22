# Sourced by the scripts that stop, wipe, roll or remove on fcstor hosts (1.2 tooling).
# require_exclusive HOST...: exit 2 with one line unless EFS_EXCLUSIVE_HOSTS is set and
# names every HOST. Names compare without a trailing .ib on both sides, so one list
# (fcstor003 or fcstor003.ib) serves all five scripts.
require_exclusive() {
    local h e ok
    local -a listed=()
    if [ -z "${EFS_EXCLUSIVE_HOSTS:-}" ]; then
        echo "refused: EFS_EXCLUSIVE_HOSTS is not set; name every host this run acts on" >&2
        exit 2
    fi
    for e in $EFS_EXCLUSIVE_HOSTS; do listed+=("${e%.ib}"); done
    for h in "$@"; do
        ok=0
        for e in "${listed[@]}"; do [ "$e" = "${h%.ib}" ] && ok=1; done
        [ "$ok" = 1 ] || { echo "refused: host ${h%.ib} is not in EFS_EXCLUSIVE_HOSTS" >&2; exit 2; }
    done
}
