#!/usr/bin/env python3
"""Reject binary firmware/module inputs in this source-only repository."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {".img", ".ko", ".zip", ".bin", ".so", ".elf", ".dtb", ".dtbo", ".cpio"}
MAGIC = (b"ANDROID!", b"VNDRBOOT", b"\x7fELF", b"PK\x03\x04", b"\x3a\xff\x26\xed")


def main() -> int:
    names = subprocess.check_output([
        "git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"
    ], cwd=ROOT).split(b"\0")
    errors = []
    for raw in filter(None, names):
        name = raw.decode("utf-8")
        p = ROOT / name
        if not p.is_file() or p.is_symlink():
            errors.append(f"{name}: unsupported non-regular file")
            continue
        with p.open("rb") as stream:
            prefix = stream.read(512)
        if p.suffix.lower() in FORBIDDEN or prefix.startswith(MAGIC) or b"\0" in prefix:
            errors.append(f"{name}: binary/device artifact is not source")
        if name.split("/")[0] in {"upstream", "local", "out", "dist"}:
            errors.append(f"{name}: generated/private directory must remain ignored")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Source hygiene passed: no tracked firmware, modules or generated/private paths.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
