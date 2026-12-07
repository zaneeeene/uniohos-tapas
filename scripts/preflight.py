#!/usr/bin/env python3
"""Read local build inputs and kernel features; never modify phone state."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import platform
import shutil
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
CONFIG_KEYS = (
    "CONFIG_ANDROID_BINDER_IPC", "CONFIG_ANDROID_BINDERFS", "CONFIG_ANDROID_BINDER_DEVICES",
    "CONFIG_SYSVIPC", "CONFIG_NAMESPACES", "CONFIG_PID_NS", "CONFIG_IPC_NS",
    "CONFIG_USER_NS", "CONFIG_NET_NS", "CONFIG_DEVTMPFS", "CONFIG_MODVERSIONS",
    "CONFIG_SECURITY_SELINUX", "CONFIG_ACCESS_TOKENID", "CONFIG_HILOG",
    "CONFIG_HIEVENT", "CONFIG_HMDFS_FS", "CONFIG_SHAREFS_FS", "CONFIG_EPFS_FS",
)
IMAGE_NAMES = ("boot.img", "init_boot.img", "vendor_boot.img", "dtbo.img",
               "vendor_dlkm.img", "system_dlkm.img", "vendor.img", "odm.img", "vbmeta.img")


def inspect_image(path: Path) -> dict:
    result = {"name": path.name, "present": path.is_file()}
    if not result["present"]:
        return result
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        header = stream.read(4096)
        digest.update(header)
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    result.update(bytes=path.stat().st_size, sha256=digest.hexdigest())
    if header.startswith(b"ANDROID!") and len(header) >= 44:
        result["format"] = "android-boot"
        result["header_version"] = struct.unpack_from("<I", header, 40)[0]
    elif header.startswith(b"VNDRBOOT") and len(header) >= 12:
        result["format"] = "android-vendor-boot"
        result["header_version"] = struct.unpack_from("<I", header, 8)[0]
    else:
        result["format"] = "not-decoded"
    result["matches_current_phone"] = "unverified"
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--images", type=Path, default=ROOT.parent / "tapas")
    # Keep captured metadata in a fixed ignored directory, never source files.
    args = ap.parse_args()
    out = ROOT / "local"
    if out.is_symlink():
        raise ValueError("Refusing symlinked output directory")
    out.mkdir(exist_ok=True)
    report = {
        "status": "inventory-only-no-runtime-verification",
        "architecture": platform.machine(),
        "free_build_bytes": shutil.disk_usage(ROOT).free,
        "tools": {key: bool(shutil.which(key)) for key in (
            "clang", "ld.lld", "make", "git", "python3", "bc", "flex", "bison",
            "cpio", "docker", "proot", "qemu-x86_64")},
        "inputs": [inspect_image(args.images / name) for name in IMAGE_NAMES],
        "phone_writes_performed": False,
        "bootloader_state_verified": False,
        "kernel_vendor_pairing_verified": False,
    }
    try:
        text = gzip.open("/proc/config.gz", "rt").read()
        config = dict(line.split("=", 1) for line in text.splitlines()
                      if line.startswith("CONFIG_") and "=" in line)
        report["kernel_config"] = {key: config.get(key, "not-set-or-not-declared") for key in CONFIG_KEYS}
    except OSError:
        report["kernel_config"] = "unavailable"
    try:
        mem = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        report["ram_total_bytes"] = int(mem["MemTotal"].split()[0]) * 1024
    except (OSError, ValueError, KeyError):
        report["ram_total_bytes"] = None
    destination = out / "preflight.json"
    destination.write_text(json.dumps(report, indent=2) + "\n")
    present = sum(row["present"] for row in report["inputs"])
    print(f"Saved private local/preflight.json: {present}/{len(IMAGE_NAMES)} reference images present.")
    print("Image hashes identify input bytes only; installed-kernel pairing and boot remain unverified.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as exc:
        print(f"preflight: {exc}", file=sys.stderr)
        sys.exit(1)
