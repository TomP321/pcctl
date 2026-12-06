#!/usr/bin/env bash
# Deploy an agent sandbox on a VPS from the repository's latest release with docker compose, then checks and a summary.
set -euo pipefail

REPOSITORY=https://github.com/TomP321/pcctl.git

if [[ -t 1 ]]; then
    R=$'\033[0m'; B=$'\033[1m'; RED=$'\033[31m'; GRN=$'\033[32m'; YEL=$'\033[33m'; CYA=$'\033[36m'; MAG=$'\033[35m'
else
    R=""; B=""; RED=""; GRN=""; YEL=""; CYA=""; MAG=""
fi
sec()  { printf "\n%s── %s ──%s\n" "$B$CYA" "$1" "$R"; }
ok()   { printf "  %s✓%s %s\n" "$GRN" "$R" "$1"; }
inf()  { printf "  %s·%s %s\n" "$CYA" "$R" "$1"; }
wrn()  { printf "  %s!%s %s\n" "$YEL" "$R" "$1"; }
fail() { printf "  %s✗%s %s\n" "$RED" "$R" "$1" >&2; }

declare -a CHK_NAME=() CHK_STATUS=() CHK_DETAIL=() FILES=()
add_chk() { CHK_NAME+=("$1"); CHK_STATUS+=("$2"); CHK_DETAIL+=("$3"); }

usage() {
    cat >&2 <<EOF
Usage: $0 [USER@VPS] [--dir DIR] [--ref TAG] [--gpu] [--no-test]

  USER@VPS    run it there from your computer (prepare the host with setup.sh as root first)
  --dir DIR   where the repository goes (default ~/pcctl); the sandbox runs in DIR/sandbox
  --ref TAG   a release tag or branch instead of the latest release
  --gpu       give the sandbox the host's NVIDIA card (adds compose.gpu.yaml)
  --no-test   skip sandboxctl test --quick at the end

Run once to create DIR/sandbox/.env, fill SERVER_NAME and CERTBOT_EMAIL, then run again to deploy.
The other settings are in DIR/sandbox/env.example; run again to update to the latest release.
EOF
    exit "${1:-2}"
}

refuse_root() {
    fail "prepare the host with setup.sh as root, then deploy as the user created by setup.sh"
    exit 1
}

# From your computer: copy deploy.sh there and run the deployment on the VPS.
remote() {
    local target="$1"; shift
    [[ "${target%%@*}" != root ]] || refuse_root
    local encoded=""
    scp -q "$0" "$target:"
    if (( $# )); then printf -v encoded '%q ' "$@"; fi
    # shellcheck disable=SC2029
    exec ssh -t "$target" "bash deploy.sh $encoded"
}

env_setting() {
    [[ -f "$SANDBOX/.env" ]] || return 0
    sed -nE "s/^[[:blank:]]*$1[[:blank:]]*=[[:blank:]]*//p" "$SANDBOX/.env" |
        tail -n 1 | sed -E "s/[[:blank:]]+#.*$//; s/[[:blank:]]+$//; s/^[\"'](.*)[\"']$/\\1/"
}

compose() { (cd "$SANDBOX" && docker compose "${FILES[@]}" "$@"); }

requirements() {
    sec "Requirements"
    local expected_uid
    expected_uid="$(env_setting SANDBOX_UID)"
    expected_uid="${expected_uid:-10001}"
    if [[ "$(id -u)" == "$expected_uid" ]]; then
        ok "user $(id -un) (UID $expected_uid)"
        add_chk "user" "PASS" "UID $expected_uid"
    else
        wrn "files of the sandbox will belong to $expected_uid, not to this user"
        add_chk "user" "WARN" "UID $(id -u), expected $expected_uid"
    fi
    if docker info >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
        ok "Docker $(docker version --format '{{.Server.Version}}') with Compose"
        add_chk "docker" "PASS" "reachable"
    else
        fail "$(id -un) cannot use Docker Compose: prepare the host with setup.sh as root, then deploy as the user created by setup.sh"
        add_chk "docker" "FAIL" "not reachable"
        return 1
    fi
    if ! command -v git >/dev/null; then
        fail "git is missing: run setup.sh as root again, or install git"
        add_chk "git" "FAIL" "missing"
        return 1
    fi
}

latest_release() {
    git ls-remote --tags --refs --sort=-v:refname "$REPOSITORY" 'v*' | sed -n '1s|.*refs/tags/||p'
}

source_tree() {
    sec "Source in $DIR"
    local ref="$REF"
    if [[ -z "$ref" ]]; then ref="$(latest_release || true)"; fi
    if [[ -z "$ref" ]]; then
        fail "cannot find the latest release of $REPOSITORY"
        add_chk "source" "FAIL" "no release found"
        return 1
    fi
    if [[ ! -d "$DIR/.git" ]]; then
        if ! git clone --quiet --depth 1 --branch "$ref" "$REPOSITORY" "$DIR"; then
            fail "cannot clone $REPOSITORY at $ref into $DIR"
            add_chk "source" "FAIL" "clone"
            return 1
        fi
    else
        # data/ and .env are ignored by git: only a change to a tracked file blocks the checkout
        if [[ -n "$(git -C "$DIR" status --porcelain --untracked-files=no)" ]]; then
            fail "$DIR has local changes (git -C $DIR status): commit or undo them, then run again"
            add_chk "source" "FAIL" "local changes"
            return 1
        fi
        # a tag, else a branch: FETCH_HEAD is what was fetched either way
        if ! git -C "$DIR" fetch --quiet --depth 1 origin "+refs/tags/$ref:refs/tags/$ref" 2>/dev/null &&
            ! git -C "$DIR" fetch --quiet --depth 1 origin "$ref"; then
            fail "cannot fetch $ref from $REPOSITORY"
            add_chk "source" "FAIL" "fetch"
            return 1
        fi
        git -C "$DIR" -c advice.detachedHead=false checkout --quiet FETCH_HEAD
    fi
    ok "$ref ($(git -C "$DIR" rev-parse --short HEAD))"
    add_chk "source" "PASS" "$ref"
}

configuration() {
    sec "Configuration in $SANDBOX"
    if [[ ! -f "$SANDBOX/.env" ]]; then
        cp "$SANDBOX/env.example" "$SANDBOX/.env"
        inf "created $SANDBOX/.env from env.example"
    fi
    if [[ -z "$(env_setting SERVER_NAME)" || -z "$(env_setting CERTBOT_EMAIL)" ]]; then
        fail "fill $SANDBOX/.env (SERVER_NAME, CERTBOT_EMAIL; with an IP or a name without public DNS also NGINX_USE_LOCAL_CA=1), then run deploy.sh again"
        add_chk "configuration" "FAIL" "fill .env, run again"
        return 1
    fi
    FILES=(-f compose.yaml -f compose.prod.yaml)
    # a GPU chosen on an earlier run stays chosen
    if (( GPU )) || grep -qx compose.gpu.yaml "$SANDBOX/data/compose-files" 2>/dev/null; then
        FILES+=(-f compose.gpu.yaml)
    fi
    mkdir -p "$SANDBOX/data"
    printf '%s\n' "${FILES[@]}" | grep -v '^-f$' >"$SANDBOX/data/compose-files"
    ok "$(env_setting SERVER_NAME): ${FILES[*]}"
    add_chk "configuration" "PASS" "$(env_setting SERVER_NAME)"
}

other_folder() {
    local name
    name="$(env_setting SANDBOX_NAME)"
    docker ps --all --filter "label=com.docker.compose.project=${name:-sandbox}" \
        --format '{{.Label "com.docker.compose.project.working_dir"}}' | grep -vx "$SANDBOX" | head -n 1
}

start() {
    sec "Start"
    local other
    other="$(other_folder || true)"
    if [[ -n "$other" ]]; then
        fail "the sandbox '$(env_setting SANDBOX_NAME)' already runs from $other: keep it there with python3 $SANDBOX/sandboxctl upgrade $other, or set another SANDBOX_NAME in .env"
        add_chk "start" "FAIL" "name used in $other"
        return 1
    fi
    if ! compose up -d --build; then
        fail "docker compose up failed: see above"
        add_chk "start" "FAIL" "compose up"
        return 1
    fi
    local health=""
    for ((try = 0; try < 150; try++)); do
        health="$(compose ps --format '{{.Health}}' sandbox 2>/dev/null || true)"
        [[ "$health" == healthy ]] && break
        sleep 2
    done
    if [[ "$health" == healthy ]]; then ok "the sandbox is healthy"; add_chk "start" "PASS" "healthy"
    else fail "the sandbox is not healthy: ${health:-not running} (logs: docker compose ${FILES[*]} logs sandbox)"; add_chk "start" "FAIL" "${health:-not running}"; return 1; fi
}

checks() {
    sec "Checks"
    local port server_name code=000
    port="$(env_setting HTTPS_PORT)"
    port="${port:-443}"
    server_name="$(env_setting SERVER_NAME)"
    # the proxy makes its Diffie-Hellman parameters and certificate on its first start
    for ((try = 0; try < 150; try++)); do
        code="$(curl -ks -o /dev/null -w '%{http_code}' --max-time 5 "https://127.0.0.1:$port/healthz" || true)"
        [[ "$code" == 200 ]] && break
        sleep 2
    done
    if [[ "$code" == 200 ]]; then ok "https on port $port answers"; add_chk "https" "PASS" "200"
    else fail "https on port $port: HTTP $code"; add_chk "https" "FAIL" "HTTP $code"; fi
    code="$(curl -ks -o /dev/null -w '%{http_code}' --max-time 5 "https://$server_name:$port/healthz" || true)"
    if [[ "$code" == 200 ]]; then ok "https through $server_name answers"; add_chk "https domain" "PASS" "200"
    else wrn "https through $server_name: HTTP $code (check DNS)"; add_chk "https domain" "WARN" "HTTP $code"; fi
    local states bad
    if ! states="$(compose ps --all --format '{{.Service}} {{.Status}}')"; then
        wrn "docker compose ps failed in $SANDBOX"; add_chk "containers" "WARN" "unknown"
    fi
    # init runs once and exits: only the long-running services must be up
    bad="$(grep -v '^init ' <<<"${states:-}" | grep -iE 'restarting|exited|unhealthy|created' || true)"
    if [[ -n "${states:-}" && -z "$bad" ]]; then ok "every container up"; add_chk "containers" "PASS" "all up"
    elif [[ -z "${states:-}" ]]; then :
    else wrn "containers not well:"; while read -r line; do inf "$line"; done <<<"$bad"; add_chk "containers" "WARN" "$(wc -l <<<"$bad") not well"; fi
    if (( ! TEST )); then
        add_chk "test --quick" "WARN" "skipped"
        return
    fi
    local log="$SANDBOX/data/deploy-test.log"
    if python3 "$SANDBOX/sandboxctl" test "$SANDBOX" --quick >"$log" 2>&1; then
        ok "sandboxctl test --quick"; add_chk "test --quick" "PASS" "all good"
    else
        fail "sandboxctl test --quick:"; grep FAIL "$log" | sed 's/^/    /' >&2 || true
        add_chk "test --quick" "FAIL" "see data/$(basename "$log")"
    fi
}

connect() {
    sec "Connect"
    local port url shown
    port="$(env_setting HTTPS_PORT)"
    url="https://$(env_setting SERVER_NAME)$([[ -z "$port" || "$port" == 443 ]] || printf ':%s' "$port")"
    inf "admin: $url/admin/   MCP: $url/mcp"
    # the bootstrap prints the admin password and the first API key once, on the first start
    shown="$(compose logs --no-log-prefix init 2>/dev/null | grep -A1 -E '^(Admin username|Password|API key)' || true)"
    if [[ -n "$shown" ]]; then while read -r line; do inf "$line"; done <<<"$shown"
    else inf "admin password: cat $SANDBOX/data/secrets/admin_password"; fi
    inf "in $SANDBOX:"
    inf "  docker compose ${FILES[*]} exec api manage user add NAME"
    inf "  docker compose ${FILES[*]} exec api manage key add laptop --type mcp"
    inf "  docker compose ${FILES[*]} exec api manage key add ci --type api"
    inf "accounts of the agents: Settings > Accounts in the admin, or exec api manage accounts set"
    inf "client commands: python3 $SANDBOX/sandboxctl connect $SANDBOX"
    if [[ "$(env_setting NGINX_USE_LOCAL_CA)" == 1 ]]; then
        inf "the certificate comes from the sandbox's CA: sandboxctl connect saves it as local-ca.pem for the clients"
    fi
}

summary() {
    local pass=0 warn=0 fails=0 st i col sym
    for st in "${CHK_STATUS[@]}"; do
        case "$st" in PASS) pass=$((pass + 1)) ;; WARN) warn=$((warn + 1)) ;; FAIL) fails=$((fails + 1)) ;; esac
    done
    echo
    printf "%s┌─ Deploy summary ──────────────────────────────────────┐%s\n" "$B$MAG" "$R"
    for i in "${!CHK_NAME[@]}"; do
        case "${CHK_STATUS[$i]}" in
            PASS) col="$GRN"; sym="✓" ;; WARN) col="$YEL"; sym="!" ;; *) col="$RED"; sym="✗" ;;
        esac
        printf "%s│%s %s%s%s %-16s %s%-5s%s %-28.28s %s│%s\n" "$B$MAG" "$R" "$col" "$sym" "$R" "${CHK_NAME[$i]}" \
            "$col" "${CHK_STATUS[$i]}" "$R" "${CHK_DETAIL[$i]}" "$B$MAG" "$R"
    done
    printf "%s├───────────────────────────────────────────────────────┤%s\n" "$B$MAG" "$R"
    printf "%s│%s pass: %s%-3d%s  warn: %s%-3d%s  fail: %s%-3d%s  time: %-14s %s│%s\n" "$B$MAG" "$R" \
        "$GRN" "$pass" "$R" "$YEL" "$warn" "$R" "$RED" "$fails" "$R" "$(($(date +%s) - T0)) s" "$B$MAG" "$R"
    printf "%s└───────────────────────────────────────────────────────┘%s\n" "$B$MAG" "$R"
    (( fails == 0 ))
}

main() {
    T0="$(date +%s)"
    local target="" original=("$@")
    if [[ "${1:-}" == *@* ]]; then target="$1"; shift; fi
    DIR="$HOME/pcctl"; REF=""; GPU=0; TEST=1
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --dir) DIR="${2:?--dir needs a folder}"; shift ;;
            --ref) REF="${2:?--ref needs a tag or branch}"; shift ;;
            --gpu) GPU=1 ;;
            --no-test) TEST=0 ;;
            -h | --help) usage 0 ;;
            *) fail "unknown option: $1"; usage 2 ;;
        esac
        shift
    done
    if [[ -n "$target" ]]; then remote "${original[@]}"; fi
    if [[ "$(id -u)" == 0 ]]; then refuse_root; fi
    SANDBOX="$DIR/sandbox"
    if requirements && source_tree && configuration && start; then
        checks
        connect
    fi
    summary
}

main "$@"
