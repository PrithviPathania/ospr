"""Build-time version and build-info generator for OSPR (ADRs 9, 10 & 11).

This script lives strictly outside ``ospr/`` and is NEVER imported or packaged
into the runtime ``ospr`` package. Invoking it prior to ``python -m build`` or
PyInstaller emits the gitignored ``ospr/_build_info.py`` module containing
plain string constants (zero executable logic or runtime imports).
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

VALID_BUILD_CHANNELS: tuple[str, ...] = ("dev", "nightly", "rc", "release")
_REPO_ROOT: Path = Path(__file__).resolve().parent.parent
_DEFAULT_OUTPUT: Path = _REPO_ROOT / "ospr" / "_build_info.py"
_INIT_FILE: Path = _REPO_ROOT / "ospr" / "__init__.py"
_COMMIT_RE: re.Pattern[str] = re.compile(r"^[0-9a-f]{7,40}(-dirty)?$")


def _log(level: str, message: str) -> None:
    """Emit a structured timestamped build-log line to stdout (ADR 11)."""
    timestamp: str = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{timestamp}] [{level}] generate_build_info: {message}", flush=True)


def _read_package_version(init_path: Path = _INIT_FILE) -> str:
    """Extract ``__version__`` from ``ospr/__init__.py`` via Python AST."""
    tree = ast.parse(init_path.read_text(encoding="utf-8"), filename=str(init_path))
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == "__version__" and isinstance(node.value, ast.Constant):
                if isinstance(node.value.value, str) and node.value.value.strip():
                    return node.value.value.strip()
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id == "__version__"
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                    and node.value.value.strip()
                ):
                    return node.value.value.strip()
    raise ValueError(f"Could not locate __version__ in {init_path}")


def _resolve_git_commit(repo_root: Path) -> str:
    """Resolve short lowercase git SHA (plus ``-dirty`` if tracked files differ)."""
    try:
        sha_proc = subprocess.run(
            ["git", "rev-parse", "--short=7", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        sha: str = sha_proc.stdout.strip().lower()
        if not sha:
            return "dev"
        status_proc = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        if status_proc.stdout.strip():
            return f"{sha}-dirty"
        return sha
    except (OSError, subprocess.SubprocessError):
        return "dev"


def _resolve_build_date(explicit_date: str | None) -> str:
    """Resolve ISO-8601 UTC build timestamp, honoring ``SOURCE_DATE_EPOCH``."""
    if explicit_date is not None:
        cleaned: str = explicit_date.strip()
        if not cleaned:
            raise ValueError("--build-date must not be empty.")
        return cleaned

    raw_epoch: str = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if raw_epoch:
        try:
            epoch_seconds: int = int(raw_epoch)
        except ValueError as exc:
            raise ValueError(f"Invalid SOURCE_DATE_EPOCH value: {raw_epoch!r}") from exc
        return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_single_line(field_name: str, value: str) -> str:
    """Ensure generated string constants never contain control characters."""
    cleaned: str = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in cleaned):
        raise ValueError(f"{field_name} contains disallowed control characters.")
    return cleaned


def render_build_info_source(
    *,
    git_commit: str,
    build_number: str,
    build_date: str,
    build_channel: str,
) -> str:
    """Render the plain-constants Python source for ``ospr/_build_info.py``."""
    if build_channel not in VALID_BUILD_CHANNELS:
        raise ValueError(
            f"Unsupported build channel {build_channel!r}; "
            f"expected one of {', '.join(VALID_BUILD_CHANNELS)}."
        )
    commit_clean: str = _validate_single_line("GIT_COMMIT", git_commit)
    if commit_clean != "dev" and not _COMMIT_RE.match(commit_clean):
        raise ValueError(
            f"GIT_COMMIT must be 'dev' or a lowercase hex SHA (optionally '-dirty'): "
            f"{commit_clean!r}"
        )
    number_clean: str = _validate_single_line("BUILD_NUMBER", build_number)
    date_clean: str = _validate_single_line("BUILD_DATE", build_date)

    return (
        '"""Build-time generated metadata for OSPR (ADR 9). Do not edit manually."""\n'
        "\n"
        f"GIT_COMMIT: str = {json.dumps(commit_clean)}\n"
        f"BUILD_NUMBER: str = {json.dumps(number_clean)}\n"
        f"BUILD_DATE: str = {json.dumps(date_clean)}\n"
        f"BUILD_CHANNEL: str = {json.dumps(build_channel)}\n"
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser for ``generate_build_info.py``."""
    parser = argparse.ArgumentParser(
        description=(
            "Generate gitignored ospr/_build_info.py metadata prior to packaging "
            "(ADRs 9 & 10)."
        )
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=_DEFAULT_OUTPUT,
        help="Destination path for generated _build_info.py (default: ospr/_build_info.py).",
    )
    parser.add_argument(
        "--git-commit",
        default=None,
        help="Override GIT_COMMIT (defaults to short HEAD SHA from git).",
    )
    parser.add_argument(
        "--build-number",
        default=None,
        help="Override BUILD_NUMBER (defaults to GITHUB_RUN_NUMBER or 'local').",
    )
    parser.add_argument(
        "--build-date",
        default=None,
        help="Override BUILD_DATE (defaults to UTC ISO-8601 honoring SOURCE_DATE_EPOCH).",
    )
    parser.add_argument(
        "--channel",
        choices=VALID_BUILD_CHANNELS,
        default="dev",
        help="Build channel (dev, nightly, rc, release).",
    )
    parser.add_argument(
        "--verify-tag",
        default=None,
        help=(
            "Optional git tag (e.g. v0.1.0) that must match ospr/__init__.py:__version__ "
            "after stripping leading 'v'."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning 0 on success or 1 on validation failure."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    try:
        package_version: str = _read_package_version(_INIT_FILE)
        if args.verify_tag is not None:
            raw_tag: str = str(args.verify_tag).strip()
            expected_tag: str = f"v{package_version}"
            if raw_tag != expected_tag:
                raise ValueError(
                    f"Tag {raw_tag!r} does not match ospr/__init__.py:__version__ "
                    f"({expected_tag!r})."
                )
            _log(
                "INFO", f"Verified tag {raw_tag} matches __version__={package_version}"
            )

        git_commit: str = (
            args.git_commit
            if args.git_commit is not None
            else _resolve_git_commit(_REPO_ROOT)
        )
        build_number: str = (
            args.build_number
            if args.build_number is not None
            else (os.environ.get("GITHUB_RUN_NUMBER", "").strip() or "local")
        )
        build_date: str = _resolve_build_date(args.build_date)
        build_channel: str = str(args.channel)

        source: str = render_build_info_source(
            git_commit=git_commit,
            build_number=build_number,
            build_date=build_date,
            build_channel=build_channel,
        )
        output_path: Path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(source, encoding="utf-8")

        _log(
            "INFO",
            (
                f"Wrote {output_path.name} "
                f"(version={package_version}, commit={git_commit}, "
                f"build={build_number}, channel={build_channel}, date={build_date})"
            ),
        )
    except (OSError, ValueError) as exc:
        _log("ERROR", str(exc))
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
