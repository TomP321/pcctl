#!/bin/sh
set -eu
umask 077
role="$1"
shift
case "$role" in
    api)
        busybox crond -c /etc/crontabs
        alembic upgrade head >> /var/log/api/api.log 2>&1
        exec uvicorn sandboxapi.app:app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips '*' "$@" >> /var/log/api/api.log 2>&1
        ;;
    manage) exec python -m sandboxapi.manage "$@" ;;
    bootstrap) exec python -m sandboxapi.bootstrap /data --prices /app/default-prices.json "$@" ;;
    *) echo "Unknown API role: $role" >&2; exit 1 ;;
esac
