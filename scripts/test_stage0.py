#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile and exercise the pure Stage-0 policy on the host, without device I/O."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CASES = ("slot_policy", "module_policy")


def main():
    out = ROOT / "out"
    if out.is_symlink():
        raise ValueError("out/ must not be a symlink")
    out.mkdir(exist_ok=True)
    report_path = out / "stage0-host-tests.json"
    report_path.unlink(missing_ok=True)
    compiler = shlex.split(os.environ.get("CC", "cc"))
    if not compiler:
        raise ValueError("CC must name a C compiler")
    version = subprocess.run(compiler + ["--version"], check=True, capture_output=True,
                             text=True, timeout=30).stdout.splitlines()[0]
    observations = []
    with tempfile.TemporaryDirectory(prefix="stage0-tests-", dir=out) as directory:
        for case in CASES:
            paths = [ROOT / f"stage0/{case}.c", ROOT / f"stage0/{case}.h",
                     ROOT / f"stage0/tests/test_{case}.c"]
            snapshots = [(p, p.read_bytes()) for p in paths]
            for path, data in snapshots:
                destination = Path(directory) / path.relative_to(ROOT / "stage0")
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
            binary = Path(directory) / case
            flags = ["-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2"]
            subprocess.run(compiler + flags + ["-I", directory,
                           str(Path(directory) / paths[0].name),
                           str(Path(directory) / "tests" / paths[2].name), "-o", str(binary)],
                           check=True, timeout=60)
            completed = subprocess.run([str(binary)], check=True, capture_output=True,
                                       text=True, timeout=20)
            print(completed.stdout, end="")
            observations.append(dict(
                case=case, exit_code=completed.returncode,
                sources=[dict(path=str(p.relative_to(ROOT)),
                              sha256=hashlib.sha256(data).hexdigest()) for p, data in snapshots],
            ))
    report = dict(kind="stage0-host-policy-tests", compiler=version,
                  compiler_command=compiler, compile_flags=flags, cases=observations,
                  device_io_performed=False, physical_boot_tested=False,
                  uniohos_kernel_integration=False)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Stage-0 host policy tests passed; hardware and boot remain unverified.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Stage-0 host tests failed: {exc}", file=sys.stderr)
        sys.exit(1)
