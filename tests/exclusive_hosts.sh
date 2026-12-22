# Sourced by the scripts that stop, wipe, roll or remove on fcstor hosts (1.2 tooling).
# require_exclusive HOST...: exit 2 with one line unless EFS_EXCLUSIVE_HOSTS is set and
# names every HOST. Write each HOST exactly as the calling script names it (fcstor003.ib
# in run_tests.sh and wipe_cluster.sh, fcstor003 in cluster.sh and roll_efsd.sh).
require_exclusive() {
    local h
    if [ -z "${EFS_EXCLUSIVE_HOSTS:-}" ]; then
        echo "refused: EFS_EXCLUSIVE_HOSTS is not set; name every host this run acts on" >&2
        exit 2
    fi
    for h in "$@"; do
        case " $EFS_EXCLUSIVE_HOSTS " in
            *" $h "*) ;;
            *) echo "refused: host $h is not in EFS_EXCLUSIVE_HOSTS" >&2; exit 2 ;;
        esac
    done
}
