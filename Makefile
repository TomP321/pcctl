# Development tasks. `make check` is what CI runs. ruff and mypy: `pipx install ruff; pipx install mypy==1.18.2`, or any environment
# that has them on the PATH.
SHELL_SCRIPTS = scripts/install.sh scripts/setup.sh scripts/deploy.sh scripts/db_utility.sh scripts/docker_volume_move.sh scripts/docker_cleanup.sh scripts/swap.sh sandbox/image/bin/sandbox-run sandbox/image/bin/systemd-run sandbox/image/bin/codex sandbox/docker/api/docker-entrypoint.sh sandbox/docker/api/manage sandbox/docker/nginx/watch-keys.sh

.PHONY: check test test-ensure lint format types images sandboxctl
check: lint types test

# Unit tests: no desktop and no Docker needed.
test: sandboxctl
	python3 -m unittest discover -s tests

# The registration in Claude Code and Codex against a throw-away HOME (both must be installed).
test-ensure:
	python3 tests/isolated_ensure_test.py "`mktemp -d`"

# Format, rules (pyproject.toml), shell scripts; sandboxctl and the backend module it imports must still parse on
# the Python 3.9 of macOS.
lint:
	ruff format --check .
	ruff check .
	shellcheck -S warning $(SHELL_SCRIPTS)
	python3 -c "import ast; from pathlib import Path; [ast.parse(p.read_text(), filename=str(p), feature_version=(3, 9)) for p in [Path('sandbox/sandboxctl'), *Path('sandbox/api/sandboxapi/agent_accounts').rglob('*.py'), Path('sandbox/api/sandboxapi/bootstrap.py'), Path('sandbox/api/sandboxapi/key_files.py'), *Path('sandbox/src').rglob('*.py')]]"

format:
	ruff format .
	ruff check --fix .

# mypy 1.18 supports Python 3.9. Newer versions may only support 3.10+; use MYPY_PYTHON=3.10
# for a local fallback when an older mypy is unavailable. CI always checks 3.9.
MYPY_PYTHON ?= 3.9
types:
	mypy --strict --python-version $(MYPY_PYTHON) sandbox/src/sandboxctl
	mypy --strict --python-version 3.12 sandbox/image/lib/sandboxd
	mypy --strict --python-version 3.12 pcctl bin/pcctl

# Package the sources and resources, not caches, as an executable standard-library zipapp; with them the bundle that
# `sandboxctl init` writes: the compose files, env.example and docker/ under bundle/, the backend under api-source/.
sandboxctl:
	mkdir -p dist
	python3 -c "import zipapp; zipapp.create_archive('sandbox/src', 'dist/sandboxctl', interpreter='/usr/bin/env python3', main='sandboxctl.__main__:entrypoint', filter=lambda p: '__pycache__' not in p.parts and p.suffix != '.pyc')"
	python3 -c "import zipfile; from pathlib import Path; root=Path('sandbox/api'); archive=zipfile.ZipFile('dist/sandboxctl', 'a'); [archive.write(p, 'api-source/'+str(p.relative_to(root))) for p in root.rglob('*') if p.is_file() and not any(v.startswith('.') or v in ('tests', '__pycache__') for v in p.relative_to(root).parts)]; archive.close()"

	python3 -c "import zipfile; archive=zipfile.ZipFile('dist/sandboxctl', 'a'); archive.write('sandbox/image/share/prices.json', 'prices.json'); archive.close()"
	python3 -c "import zipfile; from pathlib import Path; root=Path('sandbox'); archive=zipfile.ZipFile('dist/sandboxctl', 'a'); [archive.write(p, 'bundle/'+str(p.relative_to(root))) for p in [*sorted(root.glob('compose*.yaml')), root/'env.example', *sorted((root/'docker').rglob('*'))] if p.is_file() and '__pycache__' not in p.parts]; archive.close()"

SOURCE ?= https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json
.PHONY: prices
prices:
	PYTHONPATH=sandbox/api python3 -m sandboxapi.pricing sandbox/image/share/prices.json --source "$(SOURCE)"

# Build and audit the four images locally (see sandbox/docs/build).
images:
	sandbox/sandboxctl build -t agent-sandbox:cpu --flavor all

.PHONY: admin
admin:
	[ -d admin/node_modules ] || (cd admin && npm ci --no-audit --no-fund)
	cd admin && npm run check && npm run build
	rm -rf sandbox/docker/nginx/admin
	cp -R admin/dist sandbox/docker/nginx/admin


API_VENV ?= $(HOME)/.cache/pcctl-dev/api-venv
.PHONY: api-check
api-check:
	cd sandbox/api && $(API_VENV)/bin/ruff format --check . && $(API_VENV)/bin/ruff check .
	cd sandbox/api && $(API_VENV)/bin/mypy --strict sandboxapi
	cd sandbox/api && $(API_VENV)/bin/python -m unittest discover -s tests
