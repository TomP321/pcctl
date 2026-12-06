# Scripts

Each is a release file: `curl -fsSLO https://github.com/TomP321/pcctl/releases/latest/download/NAME`.

| Script | Where, as whom | What it does |
|---|---|---|
| [`install.sh`](install.sh) | a GNOME/Wayland desktop, as you | gets pcctl's sources into `~/.local/share/pcctl`, runs `pcctl ensure`; again to update |
| [`setup.sh`](setup.sh) | your computer (`root@VPS`) or a Debian or Ubuntu VPS as root, once | packages (git among them), Docker, user and group `agent` (UID/GID 10001), in the docker group with root's SSH keys, ufw open to SSH, 80 and 443 (`--no-firewall` to skip) |
| [`db_utility.sh`](db_utility.sh) | the sandbox's host | dump and restore the database or, with `--data`, the files ([below](#backups)) |
| [`deploy.sh`](deploy.sh) | your computer (`agent@VPS`) or the VPS as `agent` | clones the latest release tag into `~/pcctl` (fetches and checks out the newest on later runs), creates `sandbox/.env` from `env.example` on the first run; after configuration, `docker compose -f compose.yaml -f compose.prod.yaml [-f compose.gpu.yaml] up -d --build`, then checks and a summary; exit 1 when a check failed |

Prepare the host once with `bash setup.sh root@VPS` (optionally `--env .env`), then run
`bash deploy.sh agent@VPS` once. On the VPS, edit `~/pcctl/sandbox/.env` (set `SERVER_NAME` and
`CERTBOT_EMAIL`, or set `NGINX_USE_LOCAL_CA=1` with a private host name or IP address), then run the same
command again. As `agent` on the VPS, `bash deploy.sh` has the same two-step flow. The scripts never call
each other; `deploy.sh` refuses root. The four account keys are `SANDBOX_USER=agent`,
`SANDBOX_GROUP=agent`, `SANDBOX_UID=10001`, `SANDBOX_GID=10001`. Setup reads only these keys
from the optional env file (plain key=value, never sourced), copying the file to the VPS if remote.
Set the same values in the deployment’s `.env` and deploy as the configured user. The IDs must match the
image’s `agent` account (custom IDs require an image built with `AGENT_UID` and `AGENT_GID`).
Setup refuses an existing conflicting account instead of changing it. An existing host account with the
expected IDs may be kept by setting its actual user and group names in both files.

`deploy.sh` checks: user (configured `SANDBOX_UID`, otherwise a warning), Docker and Compose reachable, git,
the release checked out (refused with local changes to tracked files), `.env` filled, no other folder running a
project of the same `SANDBOX_NAME`, the sandbox healthy after `up`, HTTPS on loopback and the configured
`SERVER_NAME` and `HTTPS_PORT` (the latter is a warning if DNS is not ready), the containers' state (the one-shot
`init` excepted), `sandboxctl test --quick` from the checkout (`--no-test` to skip; its output in
`sandbox/data/deploy-test.log`). It prints the admin password of the first start and the `manage` commands.
`--gpu` adds `compose.gpu.yaml` (kept on later runs), `--ref TAG` deploys another tag or branch, `--dir DIR`
clones elsewhere than `~/pcctl`.

## Backups

[`db_utility.sh`](db_utility.sh), on the host of a running sandbox, writes into the current folder:

```
bash db_utility.sh --dump                    # postgresql_YYYYMMDD.sql
bash db_utility.sh --restore FILE            # the api is stopped meanwhile
bash db_utility.sh --dump --data             # sandbox-data_YYYYMMDD.tar.gz
bash db_utility.sh --restore FILE --data     # the services are stopped meanwhile
```

The database dump is SQL with `--clean`: a restore replaces the tables. `--data` takes `data/` and the volumes
`home`, `tasks`, `workers`, `local_ca` and `letsencrypt` with their numeric owners; a restore empties them first
and keeps `data/secrets/postgres_password`, the one the database volume was created with. `--name` for a
`SANDBOX_NAME` other than `sandbox`. The containers are found by name (`NAME-postgres-1`, `NAME-api-1`), the
compose files and folder from their labels; the files go through a container of the api image, root, no network.
On a new host: deploy, restore `--data`, then the database.

Options: `bash deploy.sh --help`, `bash setup.sh --help`. The sandbox's own commands: [sandbox](../sandbox/README.md).
