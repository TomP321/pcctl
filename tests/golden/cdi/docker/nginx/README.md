# Reverse proxy

This build context runs the TLS proxy as the deployment account. It serves the React admin bundle,
authenticates MCP and direct monitor clients, and sends /api/ to the administration service.
The entrypoint starts crond and watch-keys.sh. The watcher compares the checksums of api_keys.map
and restrictions.conf every two seconds and checks configuration and reloads nginx after a change. It checks once after startup, too, so publication cannot race nginx initialization. Reads of the maps follow
atomic replacements in the read-only directory mount. File and media responses are not buffered.
