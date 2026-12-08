# Scripts

Each is a release file: `curl -fsSLO https://github.com/TomP321/pcctl/releases/latest/download/NAME`.

| Script | Where, as whom | What it does |
|---|---|---|
| [`install.sh`](install.sh) | a GNOME/Wayland desktop, as you | gets pcctl's sources into `~/.local/share/pcctl`, runs `pcctl ensure`; again to update |
| [`setup.sh`](setup.sh) | your computer (`root@VPS`) or a Debian or Ubuntu VPS as root, once | packages (git, rsync, sudo among them), Docker, user and group `agent` (UID/GID 10001), in the docker group with root's SSH keys, ufw open to SSH, 80 and 443 (`--no-firewall` to skip); with [`setup-env`](#setup-env) also the user's own SSH key, password and Docker Hub login |
| [`setup-env.template`](setup-env.template) | beside `setup.sh`, copied to `setup-env` | the settings of the host that are secrets ([below](#setup-env)) |
| [`db_utility.sh`](db_utility.sh) | the sandbox's host | dump and restore the database or, with `--data`, the files ([below](#backups)) |
| [`docker_volume_move.sh`](docker_volume_move.sh) | the host, as root | moves a Docker volume to another disk and back ([below](#the-hosts-disk)) |
| [`docker_cleanup.sh`](docker_cleanup.sh) | the host, as root | removes every container, image and build cache; keeps the volumes ([below](#the-hosts-disk)) |
| [`swap.sh`](swap.sh) | the host, as root | a swap file until the next reboot ([below](#the-hosts-disk)) |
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

## setup-env

```
cp setup-env.template setup-env    # fill what you need
bash setup.sh root@VPS             # or on the VPS as root: bash setup.sh
```

| Key (all optional) | |
|---|---|
| `SSH_KEY_PUB` | a public key added to the user's `authorized_keys`, beside root's keys |
| `ADMIN_PASS` | the user's password; with one it joins the sudo group, without one it has neither |
| `DOCKERHUB_USER`, `DOCKERHUB_PASS` | `docker login` as the user; a refused login is a warning |

One `KEY=value` per line, quotes allowed, no comment after a value. The file is parsed as text, never executed.
`setup.sh` takes `setup-env` beside itself or the file `--setup-env` names, copies it to the VPS when run from
your computer, and deletes it from the machine it configured when done: your own copy stays, out of git
(`.gitignore`). Run again with a changed file to change a key or the password.

## The host's disk

```
sudo bash docker_volume_move.sh --source sandbox_workers --destination /mnt/data/volumes/sandbox_workers
sudo bash docker_volume_move.sh --source sandbox_workers --restore
sudo bash docker_cleanup.sh
sudo bash swap.sh 8        # also: off, status
```

`docker_volume_move.sh` copies the data of a volume (driver `local`, `docker volume ls`) to the destination with
rsync, checks the copy, and leaves `/var/lib/docker/volumes/NAME/_data` as a symlink to it; `--restore` brings
the data back and removes the symlink. It stops the Docker daemon meanwhile (`--containers-only`: only the
containers of that volume), asks for the data's size plus 5% free (`--margin`), refuses a destination that is
not empty (`--force`), and undoes its steps when one fails. The old data stays beside the volume as
`_data.bak-DATE` until you delete it (`--no-backup`: deleted at once). `--dry-run` prints the steps.

`docker_cleanup.sh` removes every container and image of the host, not only the sandbox's, the build cache and
the unused networks; volumes are never removed, so homes, tasks, workers and the database stay, and so does
`data/`. Then it offers, one by one, to delete Docker's folders `overlay2`, `image`, `network` and `buildkit`
with the daemon stopped. Run `deploy.sh` afterwards: it pulls and builds the images again.

`swap.sh GB` replaces `/swapfile` with one of that size and turns it on; it is not written to `/etc/fstab`.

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
