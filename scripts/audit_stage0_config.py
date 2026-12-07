#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Describe selected early-init kernel capabilities; never certify boot readiness."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

SYMBOLS = {
    "CONFIG_MODULES": "module loading",
    "CONFIG_DEVTMPFS": "device node filesystem",
    "CONFIG_PROC_FS": "process filesystem",
    "CONFIG_SYSFS": "kernel device filesystem",
    "CONFIG_CONFIGFS_FS": "ConfigFS filesystem",
    "CONFIG_USB_GADGET": "USB device framework",
    "CONFIG_USB_CONFIGFS": "USB gadget configuration through ConfigFS",
    "CONFIG_USB_CONFIGFS_ACM": "candidate USB serial function",
    "CONFIG_USB_CONFIGFS_F_FS": "candidate USB FunctionFS function",
}
STATES = {"y": "built-in", "m": "matching-module-required", "n": "disabled"}
REPO_ROOT = Path(__file__).resolve().parents[1]


def audit(path):
    path = Path(path)
    data = path.read_bytes()
    return audit_bytes(data, path)


def audit_bytes(data, source):
    """Audit an already acquired snapshot; the source is a provenance label."""
    observations = {}
    for number, line in enumerate(data.decode("utf-8").splitlines(), 1):
        line = line.strip()
        # Match the full symbol token: similarly named options are independent.
        token = re.match(r"(?:#\s*)?(CONFIG_[A-Z0-9_]+)(?=[^A-Za-z0-9_]|$)", line)
        if not token or token[1] not in SYMBOLS:
            continue
        symbol = token[1]
        if symbol in observations:
            raise ValueError(f"duplicate {symbol} at line {number}")
        if line == f"# {symbol} is not set":
            value = "n"
        else:
            match = re.fullmatch(re.escape(symbol) + r"=([ymn])", line)
            if not match:
                raise ValueError(f"malformed {symbol} at line {number}")
            value = match[1]
        observations[symbol] = dict(value=value, state=STATES[value], line=number)
    return dict(
        kind="stage0-config-observations", config=str(Path(source).resolve()),
        config_sha256=hashlib.sha256(data).hexdigest(),
        capabilities=[dict(symbol=s, purpose=p, **observations.get(s, dict(
            value=None, state="unknown", line=None))) for s, p in SYMBOLS.items()],
        limitations=[
            "Configuration observations only; no boot-readiness verdict.",
            "A module setting requires a matching loadable artifact and verified dependencies.",
            "USB functions are candidates, not a selected or implemented gadget configuration.",
            "Qualcomm UDC, early-init implementation and physical boot remain unverified.",
            "This does not audit an OpenHarmony release's complete kernel interface requirements.",
        ],
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--report", required=True, help="JSON output inside out/ or dist/")
    args = parser.parse_args(argv)
    try:
        output = Path(args.report).resolve()
        if not any(output.is_relative_to(REPO_ROOT / p) for p in ("out", "dist")):
            raise ValueError("report must be inside this checkout's out/ or dist/")
        if output == Path(args.config).resolve():
            raise ValueError("report cannot overwrite its input")
        # Remove a previous report before parsing; a failed audit must not leave
        # old observations that a caller could mistake for the current input.
        if output.exists():
            output.unlink()
        report = audit(args.config)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"config audit failed: {exc}", file=sys.stderr)
        return 2
    print(f"Recorded {len(report['capabilities'])} configuration observations; boot remains unverified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
