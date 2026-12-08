#!/usr/bin/env bash
# Free the disk Docker fills on a host: every container, image and build cache goes, the volumes stay.
set -euo pipefail

if [[ -t 1 ]]; then
    R=$'\033[0m'; B=$'\033[1m'; RED=$'\033[31m'; GRN=$'\033[32m'; YEL=$'\033[33m'; CYA=$'\033[36m'
else
    R=""; B=""; RED=""; GRN=""; YEL=""; CYA=""
fi
sec()  { printf "\n%s── %s ──%s\n" "$B$CYA" "$1" "$R"; }
ok()   { printf "  %s✓%s %s\n" "$GRN" "$R" "$1"; }
inf()  { printf "  %s·%s %s\n" "$CYA" "$R" "$1"; }
wrn()  { printf "  %s!%s %s\n" "$YEL" "$R" "$1"; }
fail() { printf "  %s✗%s %s\n" "$RED" "$R" "$1" >&2; }

usage() {
    cat >&2 <<EOF
Usage: sudo $0 [-y]

Removes every Docker container and image of this host (not only the sandbox's), the build cache and the
unused networks. Volumes are never removed: the sandbox's homes, tasks and database stay, and so does data/.
Then, asking for each one, it can delete Docker's own folders (overlay2, image, network, buildkit) with the
daemon stopped, for a disk that pruning did not free. Afterwards deploy.sh pulls and builds the images again.

  -y, --yes   do not ask before the first part; the folders are always asked one by one
EOF
    exit "${1:-2}"
}

used_bytes() { du -sb "$DOCKER_ROOT" 2>/dev/null | cut -f1 || echo 0; }

human() {
    local bytes=$1
    if (( bytes >= 1073741824 )); then printf '%d.%d GB' "$(( bytes / 1073741824 ))" "$(( (bytes % 1073741824) * 10 / 1073741824 ))"
    else printf '%d MB' "$(( bytes / 1048576 ))"
    fi
}

confirm() {
    local answer
    read -r -p "  $1 [y/N]: " answer
    [[ "$answer" =~ ^[yY]$ ]]
}

stop_docker() {
    inf "stopping Docker"
    systemctl stop docker.socket 2>/dev/null || true
    systemctl stop docker
    systemctl stop containerd 2>/dev/null || true
    sleep 3
}

start_docker() {
    inf "starting Docker"
    systemctl start docker
    local attempt
    for attempt in 1 2 3 4 5 6 7 8 9 10; do
        if docker info >/dev/null 2>&1; then ok "Docker is running"; return 0; fi
        sleep 2
    done
    fail "Docker did not start after $attempt attempts: systemctl status docker"
    return 1
}

prune() {
    sec "Containers, images and caches"
    local found
    mapfile -t found < <(docker ps -q)
    if (( ${#found[@]} )); then docker stop "${found[@]}" >/dev/null; fi
    ok "${#found[@]} running container(s) stopped"
    mapfile -t found < <(docker ps -aq)
    if (( ${#found[@]} )); then docker rm -f "${found[@]}" >/dev/null; fi
    ok "${#found[@]} container(s) removed"
    mapfile -t found < <(docker images -q | sort -u)
    if (( ${#found[@]} )); then docker rmi -f "${found[@]}" >/dev/null 2>&1 || true; fi
    ok "${#found[@]} image(s) removed"
    docker system prune -a --volumes=false -f >/dev/null
    docker builder prune -a -f >/dev/null
    ok "unused data and build cache pruned"
    inf "freed so far: $(human $(( INITIAL - $(used_bytes) )))"
}

folders() {
    sec "Docker's folders"
    local folder size
    local -a chosen=()
    for folder in "$DOCKER_ROOT"/{overlay2,image,network,buildkit}; do
        [[ -d "$folder" ]] || continue
        size="$(du -sh "$folder" 2>/dev/null | cut -f1)"
        if confirm "delete $folder ($size)?"; then chosen+=("$folder"); fi
    done
    if (( ! ${#chosen[@]} )); then
        inf "no folder chosen"
        return 0
    fi
    stop_docker
    for folder in "${chosen[@]}"; do
        rm -rf -- "$folder"
        ok "$folder deleted"
    done
    start_docker
}

main() {
    local yes=0
    while [[ $# -gt 0 ]]; do
        case "$1" in
            -y | --yes) yes=1 ;;
            -h | --help) usage 0 ;;
            *) fail "unknown option: $1"; usage ;;
        esac
        shift
    done
    [[ "$(id -u)" == 0 ]] || { fail "run it as root (sudo)"; exit 1; }
    command -v docker >/dev/null || { fail "Docker is not installed"; exit 1; }
    docker info >/dev/null 2>&1 || { fail "the Docker daemon does not answer: systemctl start docker"; exit 1; }
    DOCKER_ROOT="$(docker info -f '{{.DockerRootDir}}')"
    INITIAL="$(used_bytes)"
    sec "Docker cleanup"
    inf "$DOCKER_ROOT holds $(human "$INITIAL")"
    wrn "every container and image of this host is removed, and the build cache; the volumes stay"
    if (( ! yes )) && ! confirm "go on?"; then
        inf "cancelled"
        exit 0
    fi
    prune
    folders
    sec "Result"
    local final
    final="$(used_bytes)"
    ok "freed $(human $(( INITIAL - final ))): $(human "$INITIAL") before, $(human "$final") now"
    docker system df
}

main "$@"
