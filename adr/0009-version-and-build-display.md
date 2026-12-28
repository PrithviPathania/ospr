# ADR 9: Application version and build information display

**Project-local forces.** `ospr/__init__.py` defines `__version__: str = "0.1.0"`, and `pyproject.toml` (now on `main`, using `hatchling>=1.27.0`) currently duplicates static `version = "0.1.0"` — verified against `importlib.metadata.version("ospr")` inside `.github/workflows/ci.yml`'s `build-verify` job. There is still no `setup.py`, no git tag, and no build-metadata module (`ospr/version.py` or `ospr/_build_info.py`). `OsprApplication.__init__` (`ospr/app.py`) calls `setApplicationName("OSPR")` and `setApplicationDisplayName("OSPR")`, but never calls `setApplicationVersion(__version__)`. Neither `run.py` nor `ospr/__main__.py` accepts a `--version` flag, and no UI surface displays the running version, commit, or build number. When a user hits a bug—especially across different commits, local source runs, installed wheels, or future packaged executables—neither the user nor the maintainer can tell what exact build they are running.

**Technological and security forces.** `SECURITY_REVIEW.md` strictly prohibits `subprocess`, `os.system`, `eval`, `exec`, and network calls (and notes `bandit` scans `ospr/` cleanly with zero High/Medium/Low findings). Shelling out to `subprocess.run(["git", "rev-parse", "HEAD"])` at runtime would:
1. Violate `SECURITY_REVIEW.md`'s zero-`subprocess` guarantee and trigger `bandit` (`B404`/`B603`/`B607`) findings.
2. Fail whenever `git` is not installed, in `.zip` source downloads, in `pip install`ed wheels, and in frozen executables (PyInstaller/Nuitka).
3. Add unnecessary startup latency and risk surfacing a flash console window on Windows GUI builds.

Similarly, attempting to read `.git/HEAD` directly from disk at runtime introduces hidden filesystem traversal, fails inside wheels/frozen builds, and is fragile in linked git worktrees (where `.git` is a text pointer file to another directory rather than a folder). Finally, fetching the latest version over the network to check for updates would break OSPR's strictly offline guarantee.

**Cost and maintenance forces.** Separating a static human-edited `__version__` (single source of truth in `ospr/__init__.py`) from an optional, build-time-generated `ospr/_build_info.py` module takes fewer than ~100 lines of pure standard-library Python, requires zero new runtime dependencies, works in source checkouts, worktrees, wheels, and frozen executables, and produces reproducible builds cleanly without dirtying `git status` during packaging.

## Decision

We will expose deterministic, offline, zero-`subprocess` version and build metadata via a new `ospr/version.py` module (backed by `ospr.__version__` and an optional build-time-generated `ospr/_build_info.py`), wire it into `QApplication`, display it in `SettingsDialog` ([ADR 5](0005-settings-dialog-and-persistence.md) / [ADR 6](0006-about-license-deployment-and-pipa.md)) with one-click copy, and support a `--version` CLI flag.

1. **Keep `ospr/__init__.py:__version__` as the single source of truth for Semantic Versioning.** We will retain `__version__: str = "0.1.0"` (following SemVer `MAJOR.MINOR.PATCH`, with optional pre-release suffix such as `0.2.0-rc.1`) in `ospr/__init__.py`, and switch the existing `pyproject.toml` (`hatchling>=1.27.0`) from static `version = "0.1.0"` to Hatchling dynamic versioning (`dynamic = ["version"]`, `[tool.hatch.version] path = "ospr/__init__.py"`) so package metadata and in-app version can never drift (preserving CI `build-verify`'s `ospr.__version__ == importlib.metadata.version("ospr")` check).

2. **Generate build metadata at build time (never at runtime) via `ospr/_build_info.py`.**
   - We will add `ospr/_build_info.py` to `.gitignore` so packaging/CI runs never dirty the working tree.
   - Before running a build (`python -m build`, PyInstaller, Nuitka, etc.), a CI step or tiny build helper script will generate `ospr/_build_info.py` containing plain constant assignments (no executable logic or imports):
     - `GIT_COMMIT: str` (short 7–12 character lowercase hex SHA from `git rev-parse --short HEAD`, optionally appended with `-dirty` if the build tree was modified).
     - `BUILD_NUMBER: str` (e.g., CI run number `"42"` or tag name; `"local"` if unset).
     - `BUILD_DATE: str` (ISO-8601 UTC date/timestamp, honoring `SOURCE_DATE_EPOCH` when set for reproducible builds).
     - `BUILD_CHANNEL: str` (one of `"dev"`, `"nightly"`, `"rc"`, `"release"`).
   - We will create `ospr/version.py` containing a frozen dataclass `BuildInfo` (`@dataclass(frozen=True, slots=True)`) and `get_build_info() -> BuildInfo`. It will import `ospr.__version__` and attempt `from ospr import _build_info` inside a `try / except ImportError` block; when `_build_info.py` is absent (standard local `python run.py` source run), it will populate explicit safe defaults: `git_commit="dev"`, `build_number="local"`, `build_date="source"`, `build_channel="dev"`.
   - `BuildInfo` will also record strictly non-identifying runtime metadata collected via pure stdlib/Qt APIs:
     - `distribution: str` (`"frozen"` when `getattr(sys, "frozen", False)` is `True`, otherwise `"source/package"`).
     - `python_version: str` (`platform.python_version()`).
     - `pyside6_version: str` (`PySide6.__version__` from `PySide6-Essentials`, imported lazily or with fallback `"unknown"`).
     - `qt_version: str` (`PySide6.QtCore.qVersion()`, with fallback `"unknown"`).
     - `pynput_version: str` (`importlib.metadata.version("pynput")`, catching `PackageNotFoundError` -> `"unknown"`).
     - `platform_summary: str` (e.g., `f"{platform.system()} {platform.release()} ({platform.machine()})"`—strictly excluding hostname, username, OS serial numbers, or machine IDs to stay privacy-minimal under PIPA, [ADR 6](0006-about-license-deployment-and-pipa.md)).
   - `BuildInfo` will provide two clean formatting helpers:
     - `short_label()` -> e.g., `"v0.1.0 (dev)"` for local source runs, or `"v0.2.0 (build 42, a1b2c3d)"` for CI/release builds (omitting redundant fields for `"release"` if desired, while always showing version + commit/build so users know their exact build).
     - `detailed_text()` -> multi-line plain-text summary suitable for display and clipboard copying into issue reports:
       ```text
       OSPR 0.1.0
       Build: local (commit: dev, channel: dev, date: source, mode: source/package)
       Runtime: Python 3.12.x | PySide6 6.12.0 (Qt 6.12.0) | pynput 1.8.2
       Platform: Windows 11 (AMD64)
       ```

3. **Wire version metadata into Qt, `SettingsDialog`, and the CLI.**
   - **Qt application metadata:** In `OsprApplication.__init__` (`ospr/app.py`), call `self._qt_application.setApplicationVersion(__version__)` alongside `setApplicationName("OSPR")` and `setApplicationDisplayName("OSPR")`.
   - **Settings UI:** Display `build_info.short_label()` in the subtle bottom-left footer of `SettingsDialog` ([ADR 5](0005-settings-dialog-and-persistence.md)) so users can confirm their version immediately upon opening Settings, and display the full version, build, and runtime lines inside the **About** tab header ([ADR 6](0006-about-license-deployment-and-pipa.md)) beside a `"Copy Build Info"` button writing `build_info.detailed_text()` to `QApplication.clipboard()` (with brief confirmation text such as `"Copied"`).
   - **CLI `--version` / `-V`:** In `ospr/app.py:main()`, inspect `sys.argv[1:]` (via `argparse` or a minimal check before constructing `OsprApplication` / `QApplication` / `GlobalHotkeyListener`) so `python run.py --version` and `python -m ospr --version` print `OSPR <short_label>` (or `detailed_text()`) to stdout and exit with status `0` cleanly even in headless environments without a display server or Accessibility permissions.
   - **No automatic update checker:** We will **not** query GitHub Releases or any remote server to compare versions, preserving OSPR's strictly offline guarantee.

## Rationale

- **Build-time-generated `ospr/_build_info.py` (gitignored) vs. runtime `subprocess.run(["git", ...])` (rejected).** Runtime `git` invocation violates `SECURITY_REVIEW.md`, triggers `bandit`, breaks on machines without `git` or inside wheels/executables, and adds startup overhead. Build-time generation keeps runtime code 100% pure Python with zero `subprocess` calls and produces identical output in every packaged artifact.
- **Gitignored `ospr/_build_info.py` with `ImportError` fallback vs. committing a tracked placeholder file overwritten during CI (rejected).** Overwriting a tracked file during a local build dirties `git status` and risks contributors accidentally committing ephemeral timestamps or local SHAs. Gitignoring `_build_info.py` with a clean `ImportError` fallback keeps the working tree spotless during local builds while ensuring CI-built wheels/executables always carry real build metadata.
- **Keep `ospr/__init__.py:__version__` vs. `importlib.metadata.version("ospr")` alone (rejected).** Even though `pyproject.toml` now exists on `main`, running `python run.py` or `python -m ospr` directly from a cloned repository without installing OSPR as an editable package still raises `PackageNotFoundError` from `importlib.metadata.version("ospr")`, and frozen builds may omit `.dist-info`. Keeping `__version__` inside `ospr/__init__.py` works in every execution mode and serves as Hatchling's dynamic version source.
- **Rejected alternative: `setuptools-scm` right now.** There is currently no git tag, and `setuptools-scm` does not record CI `build_number` or `build_channel`. Using `ospr/_build_info.py` supports commit SHA, build number, date, and channel directly and still allows migrating to `setuptools-scm` later if desired.
- **Assumptions, constraints, and requirements.**
  - Assumes no personally identifiable device fields (such as `platform.node()`, `socket.gethostname()`, or `getpass.getuser()`) are ever included in `BuildInfo` or `detailed_text()`.
  - Because `ospr/version.py` imports `PySide6` lazily (or only `PySide6.__version__` / `QtCore.qVersion`), it must remain runnable in headless tests (`pytest -m "not gui"`) without instantiating a `QApplication`.
  - When CI/release workflows build wheels, sdists, or frozen binaries (e.g., via `python -m build` in `.github/workflows/ci.yml` or PyInstaller in a future `.github/workflows/release.yml`), they are responsible for generating `ospr/_build_info.py` before invoking the bundler and verifying `ospr/_build_info.py` is present inside the built artifact.
  - Headless unit tests must verify: fallback `BuildInfo` defaults when `_build_info` is absent, override values when a stub `_build_info` module is injected, `short_label()` and `detailed_text()` formatting, absence of `subprocess` imports, `OsprApplication` calling `setApplicationVersion(__version__)`, and `--version` exiting `0` without starting `GlobalHotkeyListener`.

## Status

Implemented

## Consequences

- **Positive:**
  - Users can immediately see which exact version and build they are running (in Settings footer, Settings → About, and `--version` CLI) and copy a clean, privacy-safe summary for bug reports.
  - Zero `subprocess`, zero network calls, zero new runtime dependencies, and zero `bandit` findings.
  - Works uniformly across `python run.py`, `python -m ospr`, linked git worktrees, installed wheels, and frozen executables, while supporting reproducible builds via `SOURCE_DATE_EPOCH`.
- **Negative / Trade-offs:**
  - **Local source runs show `"dev"` instead of the exact git commit:** Developers running `python run.py` directly from a git checkout without running the build-info generator see `commit: dev, build: local` rather than the live `HEAD` SHA (an intentional trade-off to avoid runtime `git` execution or `.git` file reads; developers who want exact SHAs can invoke the build-info script locally).
  - **Build pipeline coupling:** Release/CI pipelines must remember to run the `ospr/_build_info.py` generation step prior to packaging, and a smoke test should assert that tagged releases do not ship with `build_channel == "dev"`.
  - **No automatic update alerts:** Users must check the repository manually for newer releases, consistent with OSPR's strictly offline design.
- **Neutral / Follow-up:**
  - Add `ospr/_build_info.py` to `.gitignore`, add `ospr/version.py`, and call `setApplicationVersion(__version__)` in `ospr/app.py`.
  - Switch `pyproject.toml` to Hatchling dynamic versioning (`path = "ospr/__init__.py"`) and run the `_build_info.py` generator before packaging in `.github/workflows/ci.yml` / future `.github/workflows/release.yml`.
