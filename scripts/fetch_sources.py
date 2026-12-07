#!/usr/bin/env python3
"""Fetch exact source commits, leaving existing or dirty checkouts untouched."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
DESTINATIONS = {"gki_sdk": "gki-sdk"}


def git(path: Path, *args: str, capture: bool = False) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), *args], check=True, text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    return result.stdout.strip() if capture else ""


def load_sources() -> dict:
    sources = json.loads((ROOT / "sources.lock.json").read_text())["sources"]
    for name, spec in sources.items():
        parsed = urlparse(spec["url"])
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            raise ValueError(f"Invalid source key: {name}")
        if not re.fullmatch(r"[0-9a-f]{40}", spec["commit"]):
            raise ValueError(f"{name}: expected a full commit hash")
        github = parsed.netloc == "github.com" and re.fullmatch(
            r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.git", parsed.path)
        aosp = (parsed.netloc == "android.googlesource.com"
                and parsed.path == "/platform/prebuilts/clang/host/linux-x86")
        if (parsed.scheme != "https" or not (github or aosp)
                or parsed.query or parsed.fragment):
            raise ValueError(f"{name}: expected an approved source repository URL")
        for path in spec.get("sparse_paths", []):
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", path) or path in {".", ".."}:
                raise ValueError(f"{name}: invalid sparse checkout path")
    return sources


def verify(name: str, spec: dict, path: Path) -> None:
    if path.is_symlink() or not (path / ".git").is_dir():
        raise ValueError(f"{name}: expected a regular Git checkout: {path}")
    head = git(path, "rev-parse", "HEAD", capture=True)
    remote = git(path, "remote", "get-url", "origin", capture=True)
    if head != spec["commit"] or remote != spec["url"]:
        raise ValueError(f"{name}: existing checkout differs from sources.lock.json")
    if git(path, "status", "--porcelain", "--untracked-files=all", capture=True):
        raise ValueError(f"{name}: checkout has local changes; refusing to overwrite")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("names", nargs="*", help="Default: builder gki_sdk core; large kernel/modules require explicit keys")
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()
    sources = load_sources()
    names = args.names or ["builder", "gki_sdk", "core"]
    for name in names:
        if name not in sources:
            raise ValueError(f"Unknown source: {name}")
    upstream = ROOT / "upstream"
    if upstream.is_symlink():
        raise ValueError("Refusing symlinked upstream directory")
    upstream.mkdir(exist_ok=True)
    for name in dict.fromkeys(names):
        spec = sources[name]
        path = upstream / DESTINATIONS.get(name, name)
        if not path.exists():
            if args.verify_only:
                raise ValueError(f"Missing checkout: {path}")
            # Failed/partial fetches stay in place for inspection; never reset or
            # delete an existing directory on the user's behalf.
            path.mkdir()
            git(path, "init", "--quiet")
            git(path, "remote", "add", "origin", spec["url"])
            git(path, "config", "remote.origin.promisor", "true")
            git(path, "config", "remote.origin.partialclonefilter", "blob:none")
            if spec.get("sparse_paths"):
                git(path, "sparse-checkout", "init", "--cone")
                git(path, "sparse-checkout", "set", "--", *spec["sparse_paths"])
            git(path, "fetch", "--depth=1", "--filter=blob:none", "--no-tags", "origin", spec["commit"])
            git(path, "checkout", "--quiet", "--detach", "FETCH_HEAD")
        verify(name, spec, path)
        print(f"{name}: verified {spec['commit']}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"fetch_sources: {exc}", file=sys.stderr)
        sys.exit(1)
