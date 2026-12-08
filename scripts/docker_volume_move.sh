#!/usr/bin/env bash
# Move the data of a Docker volume (driver "local") to another disk and leave a symlink in its place, or bring it back.
set -Eeuo pipefail

MODE="move"
DRY_RUN=0
ASSUME_YES=0
STOP_MODE="daemon"
KEEP_BACKUP=1
FORCE=0
MARGIN_PCT=5

VOL=""; DST=""
SRC=""; REAL_SRC=""; VOL_DIR=""; VOLUMES_DIR=""
BACKUP=""; STAGE=""
DOCKER_WAS_RUNNING=0
# init, copied, swapped or done: what on_exit has to undo
STATE="init"
declare -a STOPPED_CONTAINERS=()

if [[ -t 1 ]]; then
    C_B=$'\033[1;34m'; C_G=$'\033[1;32m'; C_Y=$'\033[1;33m'; C_R=$'\033[1;31m'; C_0=$'\033[0m'
else
    C_B=""; C_G=""; C_Y=""; C_R=""; C_0=""
fi
log()  { printf '%s[*]%s %s\n' "$C_B" "$C_0" "$*"; }
ok()   { printf '%s[ok]%s %s\n' "$C_G" "$C_0" "$*"; }
warn() { printf '%s[!]%s %s\n' "$C_Y" "$C_0" "$*" >&2; }
die()  { printf '%s[x]%s %s\n' "$C_R" "$C_0" "$*" >&2; exit 1; }
run()  { if (( DRY_RUN )); then printf '    %s->%s %s\n' "$C_Y" "$C_0" "$*"; else "$@"; fi; }

usage() {
    cat <<'EOF'
Usage:
  sudo docker_volume_move.sh --source VOLUME --destination PATH [options]
  sudo docker_volume_move.sh --source VOLUME --restore [options]

Move (default): the volume's data goes to PATH and a symlink takes its place:
    /var/lib/docker/volumes/VOLUME/_data -> PATH
Restore: the data comes back into /var/lib/docker/volumes/VOLUME/_data and the symlink is removed.

  -s, --source VOLUME      the Docker volume, e.g. sandbox_workers (docker volume ls)
  -d, --destination PATH   absolute path of the new place (move only)
  -r, --restore            bring the data back

  -n, --dry-run            show what would be done, change nothing
  -y, --yes                do not ask for confirmation
  -c, --containers-only    stop only the containers that use the volume, not the Docker daemon
      --no-stop            stop nothing (only when nothing writes to the volume)
      --no-backup          delete the old data right after the copy (default: kept, you delete it)
  -m, --margin PCT         free space asked beyond the size of the data (default 5; 0 = none)
  -f, --force              accept a destination that exists and is not empty
  -h, --help               this text

Examples:
  sudo ./docker_volume_move.sh --source sandbox_workers --destination /mnt/data/volumes/sandbox_workers
  sudo ./docker_volume_move.sh --source sandbox_workers --restore
  sudo ./docker_volume_move.sh -s sandbox_workers -r --dry-run
EOF
}

restore_services() {
    if (( DOCKER_WAS_RUNNING )); then
        log "Starting the Docker daemon"
        run systemctl start docker || warn "Docker did not start: start it by hand."
        (( DRY_RUN )) || sleep 2
    fi
    if (( ${#STOPPED_CONTAINERS[@]} )); then
        log "Starting the containers: ${STOPPED_CONTAINERS[*]}"
        run docker start "${STOPPED_CONTAINERS[@]}" || warn "Some containers did not start."
    fi
}

on_exit() {
    local rc=$?
    trap - EXIT
    (( rc == 0 )) && return 0
    if [[ "$STATE" == "init" ]] && (( ! DOCKER_WAS_RUNNING && ${#STOPPED_CONTAINERS[@]} == 0 )); then
        exit "$rc"
    fi
    warn "Error (exit code $rc): rolling back"
    case "$STATE" in
        swapped)
            if [[ "$MODE" == "move" ]]; then
                [[ -L "$SRC" ]] && rm -f "$SRC"
                if [[ -n "$BACKUP" && -d "$BACKUP" ]]; then
                    mv -T "$BACKUP" "$SRC" && warn "The original directory is back: $SRC"
                fi
            else
                warn "The data is already back in $SRC: nothing to roll back."
            fi
            ;;
        copied)
            if [[ -n "$STAGE" && -d "$STAGE" ]]; then
                rm -rf "$STAGE" && warn "Removed the temporary copy $STAGE (the symlink is untouched)."
            else
                warn "$SRC was not changed. The copied data was left where it is."
            fi
            ;;
    esac
    restore_services || true
    exit "$rc"
}
trap on_exit EXIT

confirm() {
    (( ASSUME_YES || DRY_RUN )) && return 0
    local answer
    read -r -p "$(printf '%s[?]%s %s [y/N] ' "$C_Y" "$C_0" "$1")" answer
    [[ "$answer" =~ ^[yY]$ ]]
}

copy_tree() {
    log "Copying the data (permissions, ACLs, xattrs and hard links kept)"
    run mkdir -p "$2"
    run rsync -aHAX --numeric-ids --delete --info=progress2 "$1"/ "$2"/
    log "Checking the copy"
    if (( ! DRY_RUN )); then
        local differences
        differences=$(rsync -aHAXn --numeric-ids --delete --itemize-changes "$1"/ "$2"/ | head -n 20)
        [[ -z "$differences" ]] || die "The copy differs from the source:"$'\n'"$differences"
    fi
    ok "Copy checked."
}

human() {
    local kb=${1:-0}
    if (( kb >= 1048576 )); then printf '%d.%d GB' "$(( kb / 1048576 ))" "$(( (kb % 1048576) * 10 / 1048576 ))"
    elif (( kb >= 1024 )); then printf '%d MB' "$(( kb / 1024 ))"
    else printf '%d KB' "$kb"
    fi
}

# df needs a directory that exists: in a dry run the destination may not
existing_ancestor() {
    local path="$1"
    while [[ ! -d "$path" && "$path" != "/" ]]; do path=$(dirname "$path"); done
    printf '%s' "$path"
}

check_space() {
    local filesystem
    filesystem=$(existing_ancestor "$1")
    NEED_KB=$(du -sk "$REAL_SRC" | cut -f1)
    MARGIN_KB=$(( NEED_KB * MARGIN_PCT / 100 ))
    REQUIRED_KB=$(( NEED_KB + MARGIN_KB ))
    AVAIL_KB=$(df -Pk "$filesystem" | awk 'NR==2{print $4}')
    FS_MOUNT=$(df -P "$filesystem" | awk 'NR==2{print $6}')
    [[ -n "$AVAIL_KB" ]] || die "Cannot read the free space of $filesystem."
    if (( AVAIL_KB < REQUIRED_KB )); then
        {
            printf '%s[x]%s Not enough space in %s (filesystem %s):\n' "$C_R" "$C_0" "$filesystem" "$FS_MOUNT"
            printf '      data to copy ...... %s\n' "$(human "$NEED_KB")"
            printf '      margin %2d%% ........ %s\n' "$MARGIN_PCT" "$(human "$MARGIN_KB")"
            printf '      needed ............ %s\n' "$(human "$REQUIRED_KB")"
            printf '      free .............. %s\n' "$(human "$AVAIL_KB")"
            printf '      missing ........... %s\n' "$(human "$(( REQUIRED_KB - AVAIL_KB ))")"
            if (( AVAIL_KB >= NEED_KB )); then
                printf '\n      The data fits, the margin does not: --margin 0 to go on anyway.\n'
            fi
        } >&2
        exit 1
    fi
}

need_arg() { [[ -n "${2:-}" && "${2:-}" != -* ]] || die "Option $1 needs a value."; }

while (( $# )); do
    case "$1" in
        -s | --source | --volume) need_arg "$1" "${2:-}"; VOL="$2"; shift ;;
        --source=* | --volume=*) VOL="${1#*=}" ;;
        -d | --destination | --dest) need_arg "$1" "${2:-}"; DST="$2"; shift ;;
        --destination=* | --dest=*) DST="${1#*=}" ;;
        -r | --restore | --undo) MODE="restore" ;;
        -n | --dry-run) DRY_RUN=1 ;;
        -y | --yes) ASSUME_YES=1 ;;
        -c | --containers-only) STOP_MODE="containers" ;;
        --no-stop) STOP_MODE="none" ;;
        --no-backup) KEEP_BACKUP=0 ;;
        -m | --margin) need_arg "$1" "${2:-}"; MARGIN_PCT="$2"; shift ;;
        --margin=*) MARGIN_PCT="${1#*=}" ;;
        -f | --force) FORCE=1 ;;
        -h | --help) usage; exit 0 ;;
        -*) usage >&2; die "Unknown option: $1" ;;
        *)
            if [[ -z "$VOL" ]]; then VOL="$1"
            elif [[ -z "$DST" ]]; then DST="$1"
            else usage >&2; die "Unexpected argument: $1"; fi ;;
    esac
    shift
done

[[ "$MARGIN_PCT" =~ ^[0-9]+$ ]] || die "--margin takes a whole percentage, not '$MARGIN_PCT'."
(( MARGIN_PCT <= 100 )) || die "--margin above 100 is not accepted."
[[ -n "$VOL" ]] || { usage >&2; echo; die "--source is missing (the name of the Docker volume)."; }
if [[ "$MODE" == "move" ]]; then
    [[ -n "$DST" ]] || { usage >&2; echo; die "--destination is missing."; }
else
    [[ -z "$DST" ]] || die "--destination does not go with --restore: the data returns to the volume's own folder."
fi

# Docker Desktop keeps its volumes inside a virtual machine: there is no _data on the host to replace
[[ "$(uname -s)" == "Linux" ]] || die "Linux only (this is $(uname -s))."
(( BASH_VERSINFO[0] >= 4 )) || die "Bash 4 or newer is needed (this is $BASH_VERSION)."
for program in mv ln readlink du df find awk; do
    command -v "$program" >/dev/null || die "Command '$program' not found."
done
[[ "$(mv --version 2>/dev/null)" == *GNU* ]] || die "GNU coreutils are needed (mv -T, readlink -m)."
(( EUID == 0 )) || die "Run it as root (sudo)."
command -v docker >/dev/null || die "Command 'docker' not found."
command -v rsync >/dev/null || die "rsync is needed (apt install rsync)."
docker info >/dev/null 2>&1 || die "The Docker daemon does not answer: start it first."
docker volume inspect "$VOL" >/dev/null 2>&1 || die "No such volume: $VOL."

DRIVER=$(docker volume inspect -f '{{.Driver}}' "$VOL")
[[ "$DRIVER" == "local" ]] || die "Driver '$DRIVER' is not supported: only 'local'."
OPTS=$(docker volume inspect -f '{{json .Options}}' "$VOL")
if [[ "$OPTS" != "null" && "$OPTS" != "{}" ]]; then
    die "The volume has options ($OPTS): it is already mapped elsewhere (bind, nfs)."
fi

SRC=$(docker volume inspect -f '{{.Mountpoint}}' "$VOL")
VOL_DIR=$(dirname "$SRC")
VOLUMES_DIR=$(dirname "$VOL_DIR")
REAL_SRC=$(readlink -f "$SRC")
[[ -d "$REAL_SRC" ]] || die "The volume's data path is broken: $SRC"

TS=$(date +%Y%m%d-%H%M%S)
mapfile -t USING < <(docker ps -a --filter "volume=$VOL" --format '{{.Names}}')
mapfile -t RUNNING < <(docker ps --filter "volume=$VOL" --format '{{.Names}}')
mapfile -t LEFTOVERS < <(find "$VOL_DIR" -maxdepth 1 -name '_data.bak-*' -type d 2>/dev/null || true)

if [[ "$MODE" == "move" ]]; then
    [[ "$DST" = /* ]] || die "The destination must be an absolute path, not '$DST'."
    DST=$(readlink -m "$DST")
    [[ "$DST" != "$REAL_SRC" ]] || die "Source and destination are the same."
    [[ "$DST" != "$VOLUMES_DIR"/* ]] || die "The destination cannot be inside $VOLUMES_DIR."
    case "$REAL_SRC" in "$DST"/*) die "The destination is a parent directory of the source." ;; esac
    DST_PARENT=$(dirname "$DST")
    [[ -d "$DST_PARENT" ]] || run mkdir -p "$DST_PARENT"
    if [[ -d "$DST" ]] && [[ -n "$(ls -A "$DST" 2>/dev/null)" ]] && (( ! FORCE )); then
        die "The destination $DST exists and is not empty: --force to overwrite it."
    fi
    CHECK_FS="$DST_PARENT"
    COPY_FROM="$REAL_SRC"; COPY_TO="$DST"
else
    if [[ ! -L "$SRC" ]]; then
        ok "The volume '$VOL' is already in its own folder: $SRC"
        if (( ${#LEFTOVERS[@]} )); then
            warn "Left from an earlier move, yours to delete:"
            printf '      %s\n' "${LEFTOVERS[@]}"
        fi
        STATE="done"; exit 0
    fi
    CHECK_FS="$VOL_DIR"
    STAGE="$VOL_DIR/_data.restore-$TS"
    COPY_FROM="$REAL_SRC"; COPY_TO="$STAGE"
fi

check_space "$CHECK_FS"

echo
if [[ "$MODE" == "move" ]]; then
    cat <<EOF
  Operation ......... MOVE
  Volume ............ $VOL
  Data now in ....... $REAL_SRC$([[ -L "$SRC" ]] && echo "  (already a symlink)")
  New place ......... $DST
  Symlink ........... $SRC -> $DST
EOF
else
    cat <<EOF
  Operation ......... RESTORE (the symlink is removed)
  Volume ............ $VOL
  Data now in ....... $REAL_SRC
  Returns to ........ $SRC   (a real directory)
  Staging copy ...... $STAGE
EOF
fi
cat <<EOF
  Data to copy ...... $(human "$NEED_KB")
  Space needed ...... $(human "$REQUIRED_KB")  (data + $MARGIN_PCT% margin)
  Free space ........ $(human "$AVAIL_KB")  on $FS_MOUNT
  Containers ........ ${USING[*]:-none}
  Running ........... ${RUNNING[*]:-none}
  Stop mode ......... $STOP_MODE
  Old data .......... $( (( KEEP_BACKUP )) && echo "kept" || echo "deleted at the end" )
  Dry run ........... $( (( DRY_RUN )) && echo yes || echo no )

EOF
confirm "Go on?" || { STATE=init; log "Cancelled."; exit 0; }

if [[ "$STOP_MODE" != "none" ]] && (( ${#RUNNING[@]} )); then
    log "Stopping the containers: ${RUNNING[*]}"
    run docker stop "${RUNNING[@]}"
    STOPPED_CONTAINERS=("${RUNNING[@]}")
fi
if [[ "$STOP_MODE" == "daemon" ]]; then
    if systemctl is-active --quiet docker 2>/dev/null; then
        DOCKER_WAS_RUNNING=1
        log "Stopping the Docker daemon"
        run systemctl stop docker.socket 2>/dev/null || true
        run systemctl stop docker
        (( DRY_RUN )) || sleep 2
    else
        warn "systemd does not manage Docker here: stop it by hand if needed."
    fi
fi

copy_tree "$COPY_FROM" "$COPY_TO"
STATE="copied"

if command -v getenforce >/dev/null 2>&1 && [[ "$(getenforce)" != "Disabled" ]]; then
    log "SELinux is on: setting the security context"
    if [[ "$MODE" == "move" ]]; then
        run chcon -R --reference="$REAL_SRC" "$COPY_TO" \
            || warn "chcon failed: see 'semanage fcontext -a -t container_file_t \"$COPY_TO(/.*)?\"'."
    elif command -v restorecon >/dev/null 2>&1; then
        run restorecon -R "$COPY_TO" || warn "restorecon failed: check the contexts by hand."
    fi
fi

if [[ "$MODE" == "move" ]]; then
    BACKUP="${REAL_SRC}.bak-${TS}"
    if [[ -L "$SRC" ]]; then
        log "Replacing the existing symlink"
        run rm -f "$SRC"
    else
        log "Setting the original directory aside: $BACKUP"
        run mv -T "$SRC" "$BACKUP"
    fi
    run ln -sfn "$DST" "$SRC"
    STATE="swapped"
    ok "Symlink made: $SRC -> $DST"
    OLD_DATA="$BACKUP"
else
    log "Removing the symlink and putting the real directory in place"
    run rm -f "$SRC"
    run mv -T "$STAGE" "$SRC"
    STAGE=""
    STATE="swapped"
    ok "Real directory back: $SRC"
    OLD_DATA="$REAL_SRC"
fi

restore_services
STATE="done"

if [[ -n "$OLD_DATA" && -e "$OLD_DATA" ]]; then
    if (( KEEP_BACKUP )); then
        echo
        warn "The old data is still in: $OLD_DATA"
        warn "Check that everything works, then: sudo rm -rf '$OLD_DATA'"
    else
        log "Deleting the old data"
        run rm -rf "$OLD_DATA"
    fi
fi
if [[ "$MODE" == "restore" ]] && (( ${#LEFTOVERS[@]} )); then
    warn "Backups of earlier moves are still there:"
    printf '      %s\n' "${LEFTOVERS[@]}"
fi

echo
ok "Done."
run docker volume inspect -f '  {{.Name}} -> {{.Mountpoint}}' "$VOL" || true
ls -ld "$SRC" 2>/dev/null || true
if [[ "$MODE" == "move" ]]; then
    printf '\n  To go back:\n      sudo %s --source %q --restore\n' "$0" "$VOL"
fi
