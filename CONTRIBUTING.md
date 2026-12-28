# Contributing to OSPR

Thanks for helping improve OSPR! Contributions are licensed under the GNU General Public License v3.0 — see [LICENSE](LICENSE).

## Before You Code

- **Typos, docs tweaks, and small bug fixes** can go straight to a pull request.
- **New features or larger changes** should start with an issue first so we can align on scope and design (see [adr/README.md](adr/README.md) for existing proposals).

## Local Setup & Checks

OSPR requires **Python 3.11+**. Create a virtual environment and install the package with dev dependencies:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

Run OSPR locally with `python run.py` (or `python -m ospr`).

Run the same checks CI runs before opening a PR:

```bash
# Lint & format (auto-format with: ruff format .)
ruff check .
ruff format --check .

# Type-check all OS branches
mypy --platform linux ospr tests
mypy --platform win32 ospr tests
mypy --platform darwin ospr tests

# Tests (headless Linux without a display: prefix with xvfb-run -a)
pytest -v -m "not gui"           # headless suite
pytest -v -m "gui"               # GUI & integration suite (or: pytest -v for all)

# Security & packaging
bandit -c pyproject.toml -r ospr
pip-audit -r requirements.txt
python -m build && twine check --strict dist/*
```

## Pull Requests

- Target `main`.
- Commit messages follow **Conventional Commits** (`feat:`, `fix:`, `docs:`, `ci:`, `chore:`, with optional scopes like `feat(toolbar): ...`).
- Every PR must pass the **CI Gate**: Ruff lint/format, `mypy` across `linux`/`win32`/`darwin`, `bandit` + `pip-audit`, headless and GUI tests (Windows Python 3.11–3.13, Ubuntu 3.12, macOS 3.12), and `build` + `twine check --strict` wheel verification.

## Reporting Issues

When filing a bug report, include:

- Clear **reproduction steps**
- **Expected vs. actual behavior**
- Your **environment**: OS (on Linux, note X11 vs. Wayland), Python version, and OSPR version or commit SHA
