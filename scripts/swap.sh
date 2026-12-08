#!/usr/bin/env bash
# Make, replace or remove a swap file at /swapfile; it is not in fstab, so it is gone after a reboot.
set -euo pipefail

SWAP_PATH="/swapfile"

if [[ -t 1 ]]; then
    R=$'\033[0m'; B=$'\033[1m'; RED=$'\033[31m'; GRN=$'\033[32m'; YEL=$'\033[33m'; CYA=$'\033[36m'
else
    R=""; B=""; RED=""; GRN=""; YEL=""; CYA=""
fi
ok()   { printf "  %s✓%s %s\n" "$GRN" "$R" "$1"; }
inf()  { printf "  %s·%s %s\n" "$CYA" "$R" "$1"; }
wrn()  { printf "  %s!%s %s\n" "$YEL" "$R" "$1"; }
fail() { printf "  %s✗%s %s\n" "$RED" "$R" "$1" >&2; }

usage() {
    cat >&2 <<EOF
Usage: sudo $0 GB | off | status

  GB       a swap file of that many whole gigabytes at $SWAP_PATH (replaces the one there)
  off      swapoff and delete $SWAP_PATH
  status   the active swap
EOF
    exit "${1:-2}"
}

teardown() {
    if grep -Fxq "$SWAP_PATH" < <(swapon --show=NAME --noheadings 2>/dev/null); then
        inf "swapoff $SWAP_PATH"
        swapoff "$SWAP_PATH"
    fi
    if [[ -f "$SWAP_PATH" ]]; then
        inf "deleting $SWAP_PATH"
        rm -f "$SWAP_PATH"
    fi
}

main() {
    (( $# == 1 )) || usage
    case "$1" in -h | --help) usage 0 ;; esac
    [[ "$(id -u)" == 0 ]] || { fail "run it as root (sudo)"; exit 1; }
    case "$1" in
        status)
            swapon --show 2>/dev/null || wrn "no active swap"
            free -h | grep -i swap || true
            return 0
            ;;
        off)
            teardown
            ok "swap removed"
            return 0
            ;;
        '' | *[!0-9]*)
            fail "not a number of gigabytes, 'off' or 'status': '$1'"
            usage
            ;;
    esac
    local gigabytes="$1" started
    (( gigabytes > 0 )) || { fail "the size must be above 0"; exit 1; }
    started="$(date +%s)"
    printf "\n%s── Swap %sG at %s ──%s\n" "$B$CYA" "$gigabytes" "$SWAP_PATH" "$R"
    teardown
    # fallocate is refused on some filesystems (btrfs, zfs): dd writes the file instead
    if ! fallocate -l "${gigabytes}G" "$SWAP_PATH" 2>/dev/null; then
        inf "fallocate refused, writing the file with dd"
        dd if=/dev/zero of="$SWAP_PATH" bs=1M count=$(( gigabytes * 1024 )) status=progress
    fi
    chmod 600 "$SWAP_PATH"
    mkswap "$SWAP_PATH" >/dev/null
    swapon "$SWAP_PATH"
    ok "${gigabytes}G of swap on in $(( $(date +%s) - started )) s (until the next reboot)"
    swapon --show
}

main "$@"
