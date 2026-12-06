#!/bin/sh
previous=""
while sleep 2; do
    current=$(cksum /etc/nginx/sandbox_keys/api_keys.map /etc/nginx/sandbox_keys/restrictions.conf 2>/dev/null) || continue
    if [ "$current" != "$previous" ] && nginx -t -q && nginx -s reload; then
        previous="$current"
    fi
done
