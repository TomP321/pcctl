"""Host preparation and deploy dispatch, with no host changes or SSH connections."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "scripts"


class ScriptTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name)
        for name in ("scp", "ssh"):
            command = self.bin / name
            command.write_text(f'#!/bin/sh\nprintf "{name}: %s\\n" "$@"\n')
            command.chmod(0o755)
        for name in (
            "docker",
            "curl",
            "apt-get",
            "systemctl",
            "groupadd",
            "useradd",
            "usermod",
            "install",
            "ufw",
            "runuser",
        ):
            command = self.bin / name
            command.write_text("#!/bin/sh\nexit 91\n")
            command.chmod(0o755)
        command = self.bin / "id"
        command.write_text('#!/bin/sh\nprintf "%s\\n" "$TEST_UID"\n')
        command.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", TEST_UID="0")

    def run_script(self, name, *args):
        return subprocess.run(["bash", str(ROOT / name), *args], env=self.env, text=True, capture_output=True)

    def test_setup_refuses_nonroot_remote_and_copies_only_itself_to_root(self):
        result = self.run_script("setup.sh", "ubuntu@fixture")
        self.assertEqual(result.returncode, 1)
        self.assertIn("requires root@VPS", result.stderr)
        self.assertEqual(result.stdout, "")
        result = self.run_script("setup.sh", "root@fixture", "--no-firewall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("scp: root@fixture:setup.sh", result.stdout)
        self.assertIn("ssh: bash setup.sh --no-firewall", result.stdout)
        self.assertNotIn("deploy.sh", result.stdout)
        result = self.run_script("setup.sh", "root@fixture")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ssh: bash setup.sh \n", result.stdout)

    def test_setup_env_parsing_defaults_and_remote_copy(self):
        body = (ROOT / "setup.sh").read_text().rsplit('\nmain "$@"', 1)[0]
        env_file = self.bin / "account settings.env"
        marker = self.bin / "executed"
        env_file.write_text(
            "# SANDBOX_USER=ignored\nSANDBOX_USER=worker # custom name\nSANDBOX_GROUP=workers\n"
            f"SANDBOX_UID=12001\nOTHER=$(touch '{marker}')\nSANDBOX_GID=12002"
        )
        fixture = """
check_system() { printf '%s:%s:%s:%s\n' "$USER_NAME" "$GROUP_NAME" "$USER_ID" "$GROUP_ID"; }
check_account() { :; }
packages() { :; }
user_account() { :; }
firewall() { :; }
main "$@"
"""
        for args, owner in [((), "agent:agent:10001:10001"), (("--env", str(env_file)), "worker:workers:12001:12002")]:
            with self.subTest(args=args):
                result = subprocess.run(
                    ["bash", "-c", body + "\n" + fixture, "setup.sh", *args],
                    env=self.env,
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(owner, result.stdout)
                self.assertIn(f"bash deploy.sh {owner.split(':')[0]}@VPS", result.stdout)
                self.assertFalse(marker.exists())
        result = self.run_script("setup.sh", "root@fixture", "--env", str(env_file), "--no-firewall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"scp: {env_file}", result.stdout)
        self.assertIn("scp: root@fixture:setup.env", result.stdout)
        self.assertIn("ssh: bash setup.sh --env setup.env --no-firewall", result.stdout)

    def test_setup_reads_setup_env_as_text_copies_it_to_the_vps_and_deletes_it_there(self):
        body = (ROOT / "setup.sh").read_text().rsplit('\nmain "$@"', 1)[0]
        marker = self.bin / "executed"
        secrets = self.bin / "setup-env"
        text = (
            'SSH_KEY_PUB="ssh-ed25519 AAAAfixture user@host"  \r\n# ADMIN_PASS=ignored\n'
            f"ADMIN_PASS=p#ss w$(touch '{marker}')rd\nDOCKERHUB_USER='hub'\nDOCKERHUB_PASS=\"\"\nOTHER=x\n"
        )
        secrets.write_text(text)
        fixture = """
check_system() { printf '[%s]\n' "$SSH_KEY_PUB" "$ADMIN_PASS" "$DOCKERHUB_USER" "$DOCKERHUB_PASS"; }
check_account() { :; }
packages() { :; }
user_account() { :; }
docker_login() { :; }
firewall() { :; }
main "$@"
"""
        result = subprocess.run(
            ["bash", "-c", body + "\n" + fixture, "setup.sh", "--setup-env", str(secrets)],
            env=self.env,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"[ssh-ed25519 AAAAfixture user@host]\n[p#ss w$(touch '{marker}')rd]\n[hub]\n[]\n", result.stdout)
        self.assertFalse(marker.exists())
        self.assertFalse(secrets.exists())
        secrets.write_text(text)
        result = self.run_script("setup.sh", "root@fixture", "--setup-env", str(secrets))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"scp: {secrets}\nscp: root@fixture:setup-env", result.stdout)
        self.assertIn("ssh: bash setup.sh --setup-env setup-env \n", result.stdout)
        self.assertNotIn("AAAAfixture", result.stdout)
        self.assertTrue(secrets.exists())

    def test_setup_rejects_invalid_account_settings_without_actions(self):
        env_file = self.bin / "invalid.env"
        for key, value in (
            ("SANDBOX_USER", "Bad"),
            ("SANDBOX_GROUP", "bad group"),
            ("SANDBOX_UID", "0"),
            ("SANDBOX_GID", "65534"),
        ):
            with self.subTest(key=key):
                env_file.write_text(f"{key}={value}\n")
                result = self.run_script("setup.sh", "root@fixture", "--env", str(env_file))
                self.assertEqual(result.returncode, 1)
                self.assertIn(key, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_deploy_checks_the_configured_uid(self):
        body = (ROOT / "deploy.sh").read_text().rsplit('\nmain "$@"', 1)[0]
        fixture = """
SANDBOX="$FIXTURE_DIR"
docker() { return 1; }
requirements || :
printf '%s:%s\n' "${CHK_STATUS[0]}" "${CHK_DETAIL[0]}"
"""
        for settings, uid, expected in [
            (None, "10001", "PASS:UID 10001"),
            ("SANDBOX_UID=12001\n", "12001", "PASS:UID 12001"),
            ("SANDBOX_UID=12001\n", "10001", "WARN:UID 10001, expected 12001"),
        ]:
            with self.subTest(settings=settings, uid=uid):
                if settings is not None:
                    (self.bin / ".env").write_text(settings)
                result = subprocess.run(
                    ["bash", "-c", body + "\n" + fixture],
                    env=dict(self.env, TEST_UID=uid, FIXTURE_DIR=str(self.bin)),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected, result.stdout)

    def test_deploy_refuses_root_without_remote_or_local_setup(self):
        for args in ((), ("root@fixture",)):
            with self.subTest(args=args):
                result = self.run_script("deploy.sh", *args)
                self.assertEqual(result.returncode, 1)
                self.assertIn(
                    "prepare the host with setup.sh as root, then deploy as the user created by setup.sh", result.stderr
                )
                self.assertEqual(result.stdout, "")

    def test_deploy_remote_copies_no_setup_script(self):
        result = self.run_script("deploy.sh", "agent@fixture", "--dir", "/home/agent/fixture")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("scp: " + str(ROOT / "deploy.sh"), result.stdout)
        self.assertIn("ssh: agent@fixture", result.stdout)
        self.assertNotIn("setup.sh", result.stdout)
        result = self.run_script("deploy.sh", "agent@fixture")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("bash deploy.sh \n", result.stdout)

    def test_deploy_usage_and_removed_options(self):
        result = self.run_script("deploy.sh", "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("[USER@VPS] [--dir DIR] [--ref TAG] [--gpu] [--no-test]", result.stderr)
        for flags in (("--domain", "example.org"), ("--email", "a@example.org"), ("--headless",)):
            with self.subTest(flags=flags):
                result = self.run_script("deploy.sh", "agent@fixture", *flags)
                self.assertEqual(result.returncode, 2)
                self.assertIn("unknown option", result.stderr)
                self.assertNotIn("scp:", result.stdout)

    def deploy_fixture(self, directory, fixture, **environ):
        body = (ROOT / "deploy.sh").read_text().rsplit('\nmain "$@"', 1)[0]
        return subprocess.run(
            ["bash", "-c", body + "\n" + fixture],
            env=dict(self.env, TEST_UID="10001", FIXTURE_DIR=str(directory), **environ),
            text=True,
            capture_output=True,
        )

    def test_deploy_without_env_writes_it_from_the_example_and_stops(self):
        directory = self.bin / "pcctl"
        (directory / "sandbox").mkdir(parents=True)
        (directory / "sandbox/env.example").write_text((ROOT.parent / "sandbox/env.example").read_text())
        fixture = """
requirements() { :; }
source_tree() { :; }
docker() { echo "docker $*" >&2; }
main --dir "$FIXTURE_DIR" --no-test
"""
        result = self.deploy_fixture(directory, fixture)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"fill {directory}/sandbox/.env (SERVER_NAME, CERTBOT_EMAIL", result.stderr)
        self.assertIn("fill .env, run again", result.stdout)
        self.assertNotIn("docker compose", result.stderr)
        self.assertEqual((directory / "sandbox/.env").read_text(), (ROOT.parent / "sandbox/env.example").read_text())

    def test_deploy_runs_compose_from_the_checkout(self):
        directory = self.bin / "pcctl"
        sandbox = directory / "sandbox"
        sandbox.mkdir(parents=True)
        (sandbox / ".env").write_text(
            'SERVER_NAME="fixture.example" # domain\nCERTBOT_EMAIL=a@example.org\nHTTPS_PORT=8443\n'
        )
        fixture = """
requirements() { :; }
source_tree() { :; }
python3() { printf 'ctl: %s\\n' "$*"; }
curl() {
    printf 'probe: %s\\n' "${@: -1}" >&2
    case "${@: -1}" in https://127.0.0.1:8443/healthz) printf 200 ;; *) printf 000 ;; esac
}
docker() {
    printf 'docker %s\\n' "$*" >&2
    case "$*" in
        *"--filter"*) ;;
        *"ps --format {{.Health}} sandbox") echo healthy ;;
        *"ps --all"*) printf 'init Exited (0)\\nproxy Up\\n' ;;
        *"logs --no-log-prefix init") printf 'Admin username: admin\\nPassword: fixture-password\\n' ;;
    esac
}
main --dir "$FIXTURE_DIR" $FIXTURE_FLAGS
"""
        for flags, files in (
            ("--no-test", "-f compose.yaml -f compose.prod.yaml"),
            ("--gpu", "-f compose.yaml -f compose.prod.yaml -f compose.gpu.yaml"),
            ("--no-test", "-f compose.yaml -f compose.prod.yaml -f compose.gpu.yaml"),
        ):
            with self.subTest(flags=flags):
                result = self.deploy_fixture(directory, fixture, FIXTURE_FLAGS=flags)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f"docker compose {files} up -d --build", result.stderr)
                self.assertEqual(
                    (sandbox / "data/compose-files").read_text(), files.replace("-f ", "").replace(" ", "\n") + "\n"
                )
                self.assertIn("probe: https://127.0.0.1:8443/healthz", result.stderr)
                self.assertIn("probe: https://fixture.example:8443/healthz", result.stderr)
                self.assertIn("Password: fixture-password", result.stdout)
                self.assertIn(f"docker compose {files} exec api manage key add laptop --type mcp", result.stdout)
                self.assertIn("every container up", result.stdout)
                log = sandbox / "data/deploy-test.log"
                if flags == "--gpu":
                    self.assertEqual(log.read_text(), f"ctl: {sandbox}/sandboxctl test {sandbox} --quick\n")
                    log.unlink()
                else:
                    self.assertFalse(log.exists())

    def test_deploy_refuses_a_name_used_by_another_folder(self):
        directory = self.bin / "pcctl"
        (directory / "sandbox").mkdir(parents=True)
        (directory / "sandbox/.env").write_text("SERVER_NAME=fixture.example\nCERTBOT_EMAIL=a@example.org\n")
        fixture = """
requirements() { :; }
source_tree() { :; }
docker() {
    case "$*" in *"--filter"*) echo /srv/other/sandbox ;; *) echo "docker $*" >&2 ;; esac
}
main --dir "$FIXTURE_DIR" --no-test
"""
        result = self.deploy_fixture(directory, fixture)
        self.assertEqual(result.returncode, 1)
        self.assertIn("already runs from /srv/other/sandbox", result.stderr)
        self.assertNotIn("up -d", result.stderr)

    def test_setup_refuses_conflicting_accounts(self):
        body = (ROOT / "setup.sh").read_text().rsplit('\nmain "$@"', 1)[0]
        fake_accounts = """
getent() {
    case "$1:$2" in
        passwd:agent) [[ "$ACCOUNT" == agent ]] || return 2 ;;
        passwd:10001) [[ "$ACCOUNT_UID" == 10001 ]] || return 2 ;;
        group:agent) [[ "$GROUP" == agent ]] || return 2 ;;
        group:10001) [[ "$GROUP_GID" == 10001 ]] || return 2 ;;
        *) return 2 ;;
    esac
    if [[ "$1" == passwd ]]; then
        printf '%s:x:%s:%s::/home/fixture:/bin/bash\\n' "$ACCOUNT" "$ACCOUNT_UID" "$ACCOUNT_GID"
    else
        printf '%s:x:%s:\\n' "$GROUP" "$GROUP_GID"
    fi
}
id() {
    case "$1" in -u) echo "$ACCOUNT_UID";; -g) echo "$ACCOUNT_GID";; esac
}
check_account
echo validated
"""
        for account, uid, gid, group, group_gid, expected in (
            ("agent", "10001", "10001", "agent", "10001", ""),
            ("agent", "1000", "10001", "agent", "10001", "another UID or GID"),
            ("agent", "10001", "1000", "agent", "10001", "another UID or GID"),
            ("other", "10001", "1000", "agent", "10001", "UID 10001 belongs to other"),
            ("other", "1000", "1000", "agent", "1000", "another GID"),
            ("other", "1000", "1000", "other", "10001", "GID 10001 belongs to other"),
            ("other", "1000", "1000", "other", "1000", ""),
        ):
            with self.subTest(account=account, uid=uid, gid=gid, group=group, group_gid=group_gid):
                result = subprocess.run(
                    ["bash", "-c", body + "\n" + fake_accounts],
                    env=dict(
                        self.env, ACCOUNT=account, ACCOUNT_UID=uid, ACCOUNT_GID=gid, GROUP=group, GROUP_GID=group_gid
                    ),
                    text=True,
                    capture_output=True,
                )
                if expected:
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(expected, result.stderr)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, "validated\n")
