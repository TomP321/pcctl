#!/usr/bin/env bash
# Prepare a Debian or Ubuntu VPS for an agent sandbox, once, as root: packages, Docker, a user, the firewall.
set -euo pipefail

# The same id as the containers' agent user, so the sandbox's files belong to it.
USER_NAME=agent GROUP_NAME=agent USER_ID=10001 GROUP_ID=10001
# From setup-env (see setup-env.template): all optional.
SSH_KEY_PUB="" ADMIN_PASS="" DOCKERHUB_USER="" DOCKERHUB_PASS=""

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
Usage: $0 [root@VPS] [--env FILE] [--setup-env FILE] [--no-firewall]

Run once as root on a Debian or Ubuntu VPS, or from your computer with root@VPS.
Then deploy as the user created here (default agent, UID/GID 10001): scripts/deploy.sh.

  --env FILE      read the four SANDBOX account settings from FILE
  --setup-env FILE
                  the user's SSH key, password and Docker Hub login (default: setup-env beside this script,
                  a copy of setup-env.template); the copy on the VPS is deleted at the end

  --no-firewall   leave the firewall alone (default: ufw lets in SSH, 80 and 443 only)
EOF
    exit "${1:-2}"
}

check_system() {
    [[ "$(id -u)" == 0 ]] || { fail "run it as root"; exit 1; }
    # shellcheck disable=SC1091
    . /etc/os-release
    [[ " ${ID:-} ${ID_LIKE:-} " == *" debian "* ]] || { fail "Debian or Ubuntu only, this is ${PRETTY_NAME:-unknown}"; exit 1; }
    ok "${PRETTY_NAME:-$ID}, $(uname -m)"
}

packages() {
    sec "Packages"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -q >/dev/null
    apt-get install -y -q ca-certificates curl git python3 rsync sudo ufw >/dev/null
    ok "ca-certificates curl git python3 rsync sudo ufw"
    if ! command -v docker >/dev/null; then
        inf "installing Docker from get.docker.com (log: /var/log/sandbox-setup-docker.log)"
        curl -fsSL https://get.docker.com | sh >/var/log/sandbox-setup-docker.log 2>&1 \
            || { fail "Docker did not install: see /var/log/sandbox-setup-docker.log"; exit 1; }
    fi
    systemctl enable --now docker >/dev/null 2>&1 || true
    if docker info >/dev/null 2>&1; then
        ok "Docker $(docker version --format '{{.Server.Version}}')"
    else
        fail "Docker is installed but its daemon is not running: systemctl status docker"
        exit 1
    fi
}

check_account() {
    local account group
    if account="$(getent passwd "$USER_NAME")"; then
        [[ "$(id -u "$USER_NAME")" == "$USER_ID" && "$(id -g "$USER_NAME")" == "$GROUP_ID" ]] \
            || { fail "$USER_NAME exists with another UID or GID; expected $USER_ID:$GROUP_ID"; exit 1; }
    fi
    if account="$(getent passwd "$USER_ID")" && [[ "${account%%:*}" != "$USER_NAME" ]]; then
        fail "UID $USER_ID belongs to ${account%%:*}, not $USER_NAME"; exit 1
    fi
    if group="$(getent group "$GROUP_NAME")" && [[ "$(cut -d: -f3 <<<"$group")" != "$GROUP_ID" ]]; then
        fail "$GROUP_NAME exists with another GID; expected $GROUP_ID"; exit 1
    fi
    if group="$(getent group "$GROUP_ID")" && [[ "${group%%:*}" != "$GROUP_NAME" ]]; then
        fail "GID $GROUP_ID belongs to ${group%%:*}, not $GROUP_NAME"; exit 1
    fi
}

user_account() {
    sec "User $USER_NAME"
    if getent group "$GROUP_NAME" >/dev/null; then
        ok "group exists"
    else
        groupadd --gid "$GROUP_ID" "$GROUP_NAME"
        ok "group created"
    fi
    if id "$USER_NAME" >/dev/null 2>&1; then
        ok "exists"
    else
        useradd --uid "$USER_ID" --gid "$GROUP_NAME" --create-home --home-dir "/home/$USER_NAME" --shell /bin/bash "$USER_NAME"
        ok "created"
    fi
    # in the docker group before the first login: no newgrp
    if [[ " $(id -nG "$USER_NAME") " != *" docker "* ]]; then
        usermod -aG docker "$USER_NAME"
    fi
    ok "in the docker group"
    local home keys
    home="$(getent passwd "$USER_NAME" | cut -d: -f6)"
    keys="$(mktemp)"
    { cat /root/.ssh/authorized_keys 2>/dev/null || true; printf '%s\n' "$SSH_KEY_PUB"; } | awk 'NF && !seen[$0]++' > "$keys"
    if [[ -s "$keys" ]]; then
        if [[ ! -d "$home/.ssh" || "$(stat -c '%a:%u:%g' "$home/.ssh")" != "700:$USER_ID:$GROUP_ID" ]]; then
            install -d -m 700 -o "$USER_NAME" -g "$GROUP_NAME" "$home/.ssh"
        fi
        if ! cmp -s "$keys" "$home/.ssh/authorized_keys" ||
            [[ "$(stat -c '%a:%u:%g' "$home/.ssh/authorized_keys")" != "600:$USER_ID:$GROUP_ID" ]]; then
            install -m 600 -o "$USER_NAME" -g "$GROUP_NAME" "$keys" "$home/.ssh/authorized_keys"
        fi
        ok "SSH keys (root's$([[ -n "$SSH_KEY_PUB" ]] && printf ' and SSH_KEY_PUB')): ssh $USER_NAME@$(hostname -I | cut -d' ' -f1)"
    else
        wrn "no SSH key for $USER_NAME (root has none, SSH_KEY_PUB is empty): log in as root and use su - $USER_NAME"
    fi
    rm -f "$keys"
    if [[ -n "$ADMIN_PASS" ]]; then
        printf '%s:%s\n' "$USER_NAME" "$ADMIN_PASS" | chpasswd
        usermod -aG sudo "$USER_NAME"
        ok "password set, in the sudo group"
    else
        inf "no password and no sudo (ADMIN_PASS is empty)"
    fi
}

docker_login() {
    [[ -n "$DOCKERHUB_USER" && -n "$DOCKERHUB_PASS" ]] || return 0
    if printf '%s' "$DOCKERHUB_PASS" | runuser -u "$USER_NAME" -- docker login -u "$DOCKERHUB_USER" --password-stdin >/dev/null 2>&1; then
        ok "logged in to Docker Hub as $DOCKERHUB_USER"
    else
        wrn "Docker Hub refused the login of $DOCKERHUB_USER: images are pulled without an account"
    fi
}

firewall() {
    sec "Firewall"
    if (( ! FIREWALL )); then
        wrn "left alone (--no-firewall)"
        return
    fi
    local ssh_port
    ssh_port="$(sshd -T 2>/dev/null | awk '$1 == "port" {print $2; exit}')"
    ufw allow "${ssh_port:-22}/tcp" >/dev/null
    ufw allow 80/tcp >/dev/null
    ufw allow 443/tcp >/dev/null
    ufw --force enable >/dev/null
    ok "ufw: ${ssh_port:-22}, 80 and 443 in, everything else closed"
    inf "the provider's firewall must let 80 and 443 in as well"
}

read_identity() {
    local file="$1" line key value
    [[ -f "$file" && -r "$file" ]] || { fail "cannot read env file: $file"; exit 1; }
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ "$line" =~ ^[[:blank:]]*(SANDBOX_USER|SANDBOX_GROUP|SANDBOX_UID|SANDBOX_GID)[[:blank:]]*=[[:blank:]]*(.*)$ ]] || continue
        key="${BASH_REMATCH[1]}"; value="${BASH_REMATCH[2]}"
        if [[ "$value" =~ ^([^[:blank:]]*)[[:blank:]]*([[:blank:]]#.*)?$ ]]; then
            value="${BASH_REMATCH[1]}"
        fi
        if [[ "$value" == \"*\" || "$value" == \'*\' ]]; then value="${value:1:-1}"; fi
        case "$key" in
            SANDBOX_USER) USER_NAME="$value" ;;
            SANDBOX_GROUP) GROUP_NAME="$value" ;;
            SANDBOX_UID) USER_ID="$value" ;;
            SANDBOX_GID) GROUP_ID="$value" ;;
        esac
    done < "$file"
}

read_setup_env() {
    local file="$1" line key value
    [[ -f "$file" && -r "$file" ]] || { fail "cannot read setup-env file: $file"; exit 1; }
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line%$'\r'}"
        [[ "$line" =~ ^[[:blank:]]*(SSH_KEY_PUB|ADMIN_PASS|DOCKERHUB_USER|DOCKERHUB_PASS)=(.*)$ ]] || continue
        key="${BASH_REMATCH[1]}"; value="${BASH_REMATCH[2]}"
        value="${value%"${value##*[![:blank:]]}"}"
        if [[ ${#value} -ge 2 && ( "$value" == \"*\" || "$value" == \'*\' ) ]]; then value="${value:1:-1}"; fi
        printf -v "$key" '%s' "$value"
    done < "$file"
}

validate_identity() {
    local key value
    for key in SANDBOX_USER SANDBOX_GROUP; do
        if [[ "$key" == SANDBOX_USER ]]; then value="$USER_NAME"; else value="$GROUP_NAME"; fi
        [[ "$value" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || { fail "$key is not a valid account name"; exit 1; }
    done
    for key in SANDBOX_UID SANDBOX_GID; do
        if [[ "$key" == SANDBOX_UID ]]; then value="$USER_ID"; else value="$GROUP_ID"; fi
        [[ "$value" =~ ^[1-9][0-9]{3,4}$ ]] && (( 10#$value >= 1000 && 10#$value <= 65533 )) \
            || { fail "$key must be an integer between 1000 and 65533"; exit 1; }
        if [[ "$key" == SANDBOX_UID ]]; then USER_ID=$((10#$value)); else GROUP_ID=$((10#$value)); fi
    done
}

remote() {
    local target="$1"
    [[ "${target%%@*}" == root ]] || { fail "setup.sh requires root@VPS, not $target"; exit 1; }
    scp -q "$0" "$target:setup.sh"
    local encoded=""
    if [[ -n "$ENV_FILE" ]]; then
        scp -q -- "$ENV_FILE" "$target:setup.env"
        encoded="--env setup.env "
    fi
    if [[ -n "$SETUP_ENV" ]]; then
        scp -q -- "$SETUP_ENV" "$target:setup-env"
        encoded+="--setup-env setup-env "
    fi
    if (( ! FIREWALL )); then encoded+="--no-firewall "; fi
    # shellcheck disable=SC2029
    exec ssh -t "$target" "bash setup.sh $encoded"
}

main() {
    local target=""
    if [[ "${1:-}" == *@* ]]; then target="$1"; shift; fi
    FIREWALL=1
    ENV_FILE=""
    SETUP_ENV=""
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --env) ENV_FILE="${2:?--env needs a file}"; shift ;;
            --setup-env) SETUP_ENV="${2:?--setup-env needs a file}"; shift ;;
            --no-firewall) FIREWALL=0 ;;
            -h | --help) usage 0 ;;
            *) fail "unknown option: $1"; usage ;;
        esac
        shift
    done
    if [[ -n "$ENV_FILE" ]]; then
        [[ "$ENV_FILE" == /* ]] || ENV_FILE="$PWD/$ENV_FILE"
        read_identity "$ENV_FILE"
    fi
    if [[ -z "$SETUP_ENV" && -f "$(dirname "$0")/setup-env" ]]; then SETUP_ENV="$(dirname "$0")/setup-env"; fi
    if [[ -n "$SETUP_ENV" ]]; then
        [[ "$SETUP_ENV" == /* ]] || SETUP_ENV="$PWD/$SETUP_ENV"
        read_setup_env "$SETUP_ENV"
    fi
    validate_identity
    if [[ -n "$target" ]]; then remote "$target"; fi
    sec "System"
    check_system
    check_account
    packages
    user_account
    docker_login
    firewall
    if [[ -n "$SETUP_ENV" ]]; then
        rm -f -- "$SETUP_ENV"
        inf "$SETUP_ENV deleted from this machine: it held passwords"
    fi
    printf "\n%sReady.%s Deploy as %s from your computer:\n" "$B$GRN" "$R" "$USER_NAME"
    printf "  bash deploy.sh %s@VPS\n" "$USER_NAME"
    printf "Fill ~/pcctl/sandbox/.env on the VPS (including the four SANDBOX account settings if customized) and run deploy.sh again.\n"
    printf "Or on the VPS:\n  su - %s\n  bash deploy.sh\n  # fill ~/pcctl/sandbox/.env\n  bash deploy.sh\n" "$USER_NAME"
}

main "$@"
