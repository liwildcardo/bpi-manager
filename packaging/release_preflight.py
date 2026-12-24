"""Fail-fast release version and tag checks shared by CI and local verification."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tomllib


def validate_release_versions(input_version: str, repo_root: Path) -> str:
    clean_input = input_version.strip()
    if clean_input.startswith("v"):
        clean_input = clean_input[1:]
    if not clean_input:
        raise ValueError("Release version must not be empty")
    project = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    web_package = json.loads((repo_root / "webui/package.json").read_text(encoding="utf-8"))
    project_version = project["project"]["version"]
    web_version = web_package["version"]
    if clean_input != project_version or web_version != project_version:
        raise ValueError(
            "Release version mismatch: "
            f"input={clean_input}, pyproject={project_version}, webui={web_version}"
        )
    return f"v{project_version}"


def verify_tag_commit(tag: str, expected_sha: str, repo_root: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", f"{tag}^{{}}"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise ValueError(f"Release tag {tag} does not exist: {result.stderr.strip()}")
    actual_sha = result.stdout.strip()
    if actual_sha != expected_sha:
        raise ValueError(
            f"Release tag {tag} points to {actual_sha}, expected checked-out commit {expected_sha}"
        )
    return actual_sha


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    versions = subparsers.add_parser("versions")
    versions.add_argument("--version", required=True)
    versions.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parent.parent)
    tag = subparsers.add_parser("tag")
    tag.add_argument("--tag", required=True)
    tag.add_argument("--expected-sha", required=True)
    tag.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    try:
        if args.command == "versions":
            print(validate_release_versions(args.version, args.repo_root))
        else:
            print(verify_tag_commit(args.tag, args.expected_sha, args.repo_root))
    except (OSError, ValueError, KeyError, json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
        print(f"Release preflight failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
