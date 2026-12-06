#!/usr/bin/env bash
# Dump and restore a sandbox's PostgreSQL database or, with --data, its files.
# shellcheck disable=SC2016 # the single-quoted scripts run in the containers
set -euo pipefail

usage() {
    cat <<'EOF'
usage: db_utility.sh --dump [--data] [--name NAME]
       db_utility.sh --restore FILE [--data] [--name NAME]

  --dump            the database into ./postgresql_YYYYMMDD.sql
  --restore FILE    the database from FILE (the api is stopped meanwhile)
  --data            the sandbox's files instead: data/ and the volumes home, tasks, workers,
                    local_ca, letsencrypt, in ./sandbox-data_YYYYMMDD.tar.gz; a restore replaces
                    them, keeping data/secrets/postgres_password, with the containers stopped
  --name NAME       the deployment's SANDBOX_NAME (default sandbox)
EOF
}

action=""
file=""
data=0
name=sandbox
while [[ $# -gt 0 ]]; do
    case $1 in
        --dump) action=dump ;;
        --restore) action=restore; file=${2:-}; shift ;;
        --data) data=1 ;;
        --name) name=${2:-}; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "db_utility: unknown option $1" >&2; usage >&2; exit 1 ;;
    esac
    shift
done
if [[ -z $action || -z $name || ( $action == restore && ! -f $file ) ]]; then
    [[ $action == restore && -n $file ]] && echo "db_utility: $file not found" >&2
    usage >&2
    exit 1
fi

postgres=$name-postgres-1
docker inspect "$postgres" >/dev/null 2>&1 || { echo "db_utility: container $postgres not found" >&2; exit 1; }
day=$(date +%Y%m%d)
volumes=(home tasks workers local_ca letsencrypt)

# the password is in a file of the container: never on a command line
psql_in() {
    docker exec -i "$postgres" sh -c 'PGPASSWORD=$(cat /run/sandbox/postgres_password) exec "$@"' sh "$@"
}

folder=$(docker inspect -f '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}' "$postgres")

# the deployment's own compose files, so that stop and start follow its dependencies
compose() {
    local files args=()
    files=$(docker inspect -f '{{ index .Config.Labels "com.docker.compose.project.config_files" }}' "$postgres")
    IFS=, read -r -a files <<<"$files"
    for each in "${files[@]}"; do args+=(-f "$each"); done
    docker compose --project-directory "$folder" -p "$name" "${args[@]}" "$@"
}

helper() {
    local mounts=(-v "$folder/data:/backup/data")
    for volume in "${volumes[@]}"; do
        if docker volume inspect "${name}_$volume" >/dev/null 2>&1; then
            mounts+=(-v "${name}_$volume:/backup/$volume")
        fi
    done
    docker run --rm -i --user 0:0 --network none "${mounts[@]}" --entrypoint sh "$name-api" -c "$1"
}

if [[ $action == dump && $data == 0 ]]; then
    out=postgresql_$day.sql
    psql_in pg_dump -U sandbox -d sandbox --clean --if-exists --no-owner >"$out" || { rm -f "$out"; exit 1; }
    ls -l "$out"
elif [[ $action == restore && $data == 0 ]]; then
    docker stop "$name-api-1" >/dev/null
    psql_in psql -q -v ON_ERROR_STOP=1 -U sandbox -d sandbox <"$file" >/dev/null
    docker start "$name-api-1" >/dev/null
    echo "db_utility: database restored from $file"
elif [[ $action == dump ]]; then
    out=sandbox-data_$day.tar.gz
    # tar exits 1 when a file changed while it was read: the sandbox keeps running
    helper 'cd /backup && tar --numeric-owner --warning=no-file-changed -czf - * || [ $? -eq 1 ]' >"$out" || { rm -f "$out"; exit 1; }
    ls -l "$out"
else
    compose stop
    helper 'cd /backup && for part in *; do find "$part" -mindepth 1 ! -path data/secrets ! -path data/secrets/postgres_password -delete; done
        tar --numeric-owner --same-owner --exclude=data/secrets/postgres_password -xzf -' <"$file"
    compose start
    echo "db_utility: files restored from $file"
fi
