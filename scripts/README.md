# Scripts

Each is a release file: `curl -fsSLO https://github.com/TomP321/pcctl/releases/latest/download/NAME`.

| Script | Where, as whom | What it does |
|---|---|---|
| [`install.sh`](install.sh) | a GNOME/Wayland desktop, as you | gets pcctl's sources into `~/.local/share/pcctl`, runs `pcctl ensure`; again to update |
| [`setup.sh`](setup.sh) | your computer (`root@VPS`) or a Debian or Ubuntu VPS as root, once | packages, Docker, user and group `agent` (UID/GID 10001), in the docker group with root's SSH keys, ufw open to SSH, 80 and 443 (`--no-firewall` to skip) |
| [`deploy.sh`](deploy.sh) | your computer (`agent@VPS`) or the VPS as `agent` | creates `.env` on the first run; after configuration, `sandboxctl init --start` (or `start` for an existing deployment), then checks and a summary; exit 1 when a check failed |

Prepare the host once with `bash setup.sh root@VPS` (optionally `--env .env`), then run
`bash deploy.sh agent@VPS` once. On the VPS, edit `~/sandbox/.env` (set `SERVER_NAME` and
`CERTBOT_EMAIL`, or set `NGINX_USE_LOCAL_CA=1` with a private host name or IP address), then run the same
command again. As `agent` on the VPS, `bash deploy.sh` has the same two-step flow. The scripts never call
each other; `deploy.sh` refuses root. The four account keys are `SANDBOX_USER=agent`,
`SANDBOX_GROUP=agent`, `SANDBOX_UID=10001`, `SANDBOX_GID=10001`. Setup reads only these keys
from the optional env file (plain key=value, never sourced), copying the file to the VPS if remote.
Set the same values in the deployment’s `.env` and deploy as the configured user. The IDs must match the
image’s `agent` account (custom IDs require an image built with `AGENT_UID` and `AGENT_GID`).
Setup refuses an existing conflicting account instead of changing it. An existing host account with the
expected IDs may be kept by setting its actual user and group names in both files.

`deploy.sh` checks: user (configured `SANDBOX_UID`, otherwise a warning), Docker reachable, `sandboxctl` present, init and start, HTTPS on loopback and the configured `SERVER_NAME` and `HTTPS_PORT` (the latter is a warning if DNS is not ready), the
containers' health, `sandboxctl test --quick` (`--no-test` to skip; its output in `DIR/deploy-test.log`).

Options: `bash deploy.sh --help`, `bash setup.sh --help`. The sandbox's own commands: [sandbox](../sandbox/README.md).
