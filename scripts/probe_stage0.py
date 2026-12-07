#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise compiled Stage-0 policies against explicit offline inputs.

Reads files supplied by the caller; never loads kernel modules or contacts the
phone. The manifest is a declared graph, not evidence of available or compatible
driver bytes. An accepted plan does not authorize or perform a runtime handoff.
"""
from __future__ import annotations

import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from audit_stage0_config import audit_bytes

ROOT = Path(__file__).resolve().parents[1]
SLOT_STATUS = {0: "resolved", 1: "missing", 2: "invalid", 3: "conflict", 4: "duplicate"}
REQUIRED_CONFIG = ("CONFIG_MODULES", "CONFIG_DEVTMPFS", "CONFIG_PROC_FS", "CONFIG_SYSFS")


class SlotResult(C.Structure):
    _fields_ = [("slot", C.c_int), ("cmdline_declarations", C.c_uint),
                ("bootconfig_declarations", C.c_uint)]


class Module(C.Structure):
    _fields_ = [("name", C.c_char_p), ("dependencies", C.POINTER(C.c_size_t)),
                ("dependency_count", C.c_size_t)]


class ModuleResult(C.Structure):
    _fields_ = [("status", C.c_int), ("module_index", C.c_size_t),
                ("dependency_index", C.c_size_t), ("planned_count", C.c_size_t),
                ("loaded_count", C.c_size_t), ("load_error", C.c_int)]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_input(path, limit):
    with Path(path).open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"input exceeds {limit} bytes: {path}")
    return data


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_manifest(data):
    manifest = json.loads(data, object_pairs_hook=unique_object)
    if (not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int
            or manifest["schema_version"] != 1
            or set(manifest) - {"schema_version", "description", "modules", "required"}):
        raise ValueError("unsupported module policy manifest schema")
    modules, required = manifest.get("modules"), manifest.get("required")
    if not isinstance(modules, list) or not 1 <= len(modules) <= 512:
        raise ValueError("manifest needs 1..512 module rows")
    names = []
    dependencies = []
    for row in modules:
        if (not isinstance(row, dict) or set(row) != {"name", "dependencies"}
                or not isinstance(row["name"], str) or "\0" in row["name"]
                or not isinstance(row["dependencies"], list)
                or any(not isinstance(d, str) for d in row["dependencies"])):
            raise ValueError("each module needs a name and dependency-name list")
        names.append(row["name"])
        dependencies.append(row["dependencies"])
    if len(set(names)) != len(names):
        raise ValueError("duplicate module name")
    if sum(map(len, dependencies)) > 8192:
        raise ValueError("manifest exceeds 8192 dependency edges")
    if (not isinstance(required, list) or not 1 <= len(required) <= 512
            or any(not isinstance(n, str) for n in required)
            or len(set(required)) != len(required)):
        raise ValueError("required seeds must be 1..512 distinct module names")
    indices = {name: i for i, name in enumerate(names)}
    for name in [*required, *(d for deps in dependencies for d in deps)]:
        if name not in indices:
            raise ValueError(f"required module or dependency absent from declared inventory: {name}")
    return names, [[indices[d] for d in deps] for deps in dependencies], [indices[n] for n in required]


def build_policy(directory):
    compiler = shlex.split(os.environ.get("CC", "cc"))
    if not compiler:
        raise ValueError("CC must name a C compiler")
    sources = [ROOT / f"stage0/{name}.{ext}" for name in ("slot_policy", "module_policy")
               for ext in ("c", "h")]
    snapshots = [(p, p.read_bytes()) for p in sources]
    source_hashes = {str(p.relative_to(ROOT)): digest(data) for p, data in snapshots}
    for path, data in snapshots:
        (Path(directory) / path.name).write_bytes(data)
    library = Path(directory) / "stage0-policy.so"
    try:
        subprocess.run(compiler + ["-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic",
                       "-O2", "-fPIC", "-shared", str(Path(directory) / sources[0].name),
                       str(Path(directory) / sources[2].name),
                       "-o", str(library)], check=True, timeout=60, capture_output=True)
    except subprocess.CalledProcessError as exc:
        raise ValueError("C policy compilation failed: " +
                         exc.stderr.decode("utf-8", errors="replace")[:8000]) from exc
    version = subprocess.run(compiler + ["--version"], check=True, capture_output=True,
                             text=True, timeout=30).stdout.splitlines()[0]
    policy = C.CDLL(str(library))
    policy.tapas_slot_resolve.argtypes = [C.c_char_p, C.c_size_t, C.c_char_p,
                                        C.c_size_t, C.POINTER(SlotResult)]
    policy.tapas_slot_resolve.restype = C.c_int
    policy.tapas_modules_plan_required.argtypes = [C.POINTER(Module), C.c_size_t,
        C.POINTER(C.c_size_t), C.c_size_t, C.POINTER(C.c_size_t), C.c_size_t,
        C.POINTER(C.c_size_t), C.POINTER(ModuleResult)]
    policy.tapas_modules_plan_required.restype = C.c_int
    policy.tapas_modules_status_name.argtypes = [C.c_int]
    policy.tapas_modules_status_name.restype = C.c_char_p
    return policy, dict(compiler=version, compiler_command=compiler, sources=source_hashes)


def probe(cmdline, bootconfig, manifest, kernel_config, policy, *, config_bytes=None):
    slot = SlotResult()
    status = policy.tapas_slot_resolve(cmdline, len(cmdline), bootconfig, len(bootconfig), C.byref(slot))
    report = dict(
        kind="stage0-offline-policy-probe", schema_version=1, status="blocked",
        inputs={"cmdline_sha256": digest(cmdline), "bootconfig_sha256": digest(bootconfig),
                "module_manifest_sha256": digest(manifest)},
        slot=dict(status=SLOT_STATUS.get(status, "unexpected-status"),
                  active_slot={1: "_a", 2: "_b"}.get(slot.slot) if status == 0 else None,
                  cmdline_declarations=slot.cmdline_declarations,
                  bootconfig_declarations=slot.bootconfig_declarations,
                  stock_or_port_slot_assigned=False),
        module_plan=dict(status="not-evaluated", order=[]), blockers=[],
        module_loading_performed=False, device_io_performed=False,
        handoff_performed=False, physical_boot_tested=False,
        kernel_vendor_abi_verified=False, boot_image_assembled=False,
        limitations=[
            "The module manifest declares identities and hard dependencies; driver bytes and completeness are not verified.",
            "Soft dependencies, builtin providers, firmware, signatures, CRCs and runtime load behavior are outside this probe.",
            "A resolved slot identifies a declaration only; no stock/test slot ownership is assigned.",
            "USB configuration flags do not implement or verify a gadget, UDC or logging channel.",
            "Accepted offline policies do not establish a working PID1, mount sequence or bootable system.",
        ],
    )
    if status != 0:
        report["blockers"].append("slot-declaration-" + report["slot"]["status"])
    try:
        names, dependencies, seeds = parse_manifest(manifest)
        encoded_names = [n.encode("ascii") for n in names]
        dep_arrays = [(C.c_size_t * len(ds))(*ds) for ds in dependencies]
        modules = (Module * len(names))(*(Module(n, ds, len(ds))
                    for n, ds in zip(encoded_names, dep_arrays)))
        seed_array = (C.c_size_t * len(seeds))(*seeds)
        order, count, result = (C.c_size_t * len(names))(), C.c_size_t(), ModuleResult()
        module_status = policy.tapas_modules_plan_required(modules, len(modules),
            seed_array, len(seed_array), order, len(order), C.byref(count), C.byref(result))
        label = policy.tapas_modules_status_name(module_status).decode("ascii")
        report["module_plan"] = dict(status=label, declared_modules=len(names),
            required=[names[n] for n in seeds],
            order=[names[order[n]] for n in range(count.value)] if module_status == 0 else [],
            module_index=result.module_index if result.module_index < len(names) else None,
            dependency_index=result.dependency_index if result.dependency_index < len(names) else None)
        if module_status != 0:
            report["blockers"].append("module-graph-" + label)
    except (UnicodeError, ValueError, TypeError, RecursionError) as exc:
        report["module_plan"] = dict(status="invalid-manifest", order=[], detail=str(exc))
        report["blockers"].append("invalid-module-manifest")
    try:
        if config_bytes is None:
            config_bytes = read_input(kernel_config, 4 * 1024 * 1024)
        config = audit_bytes(config_bytes, kernel_config)
        report["kernel_config"] = config
        report["inputs"]["kernel_config_sha256"] = config["config_sha256"]
        values = {row["symbol"]: row["value"] for row in config["capabilities"]}
        for symbol in REQUIRED_CONFIG:
            if values[symbol] != "y":
                report["blockers"].append(symbol + "-not-built-in")
    except (OSError, UnicodeError, ValueError) as exc:
        report["kernel_config"] = dict(status="invalid", detail=str(exc))
        report["blockers"].append("invalid-kernel-config")
    if not report["blockers"]:
        report["status"] = "policy-inputs-accepted"
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cmdline", "bootconfig", "manifest", "kernel-config", "report"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args(argv)
    output = Path(args.report).resolve()
    if not any(output.is_relative_to(ROOT / p) for p in ("out", "dist")):
        raise ValueError("report must be inside this checkout's out/ or dist/")
    inputs = [Path(p).resolve() for p in (args.cmdline, args.bootconfig, args.manifest, args.kernel_config)]
    if output in inputs:
        raise ValueError("report cannot overwrite an input")
    output.unlink(missing_ok=True)
    cmdline, bootconfig = [read_input(p, 65536) for p in inputs[:2]]
    manifest = read_input(inputs[2], 1024 * 1024)
    # Bound admission before the existing configuration auditor reads it.
    config_bytes = read_input(inputs[3], 4 * 1024 * 1024)
    out = ROOT / "out"
    if out.is_symlink():
        raise ValueError("out/ must not be a symlink")
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="stage0-probe-", dir=out) as directory:
        policy, provenance = build_policy(directory)
        report = probe(cmdline, bootconfig, manifest, inputs[3], policy, config_bytes=config_bytes)
    report["compiled_policy"] = provenance
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Stage-0 {report['status']}: {len(report['blockers'])} blockers; no modules loaded or handoff performed.")
    return 0 if report["status"] == "policy-inputs-accepted" else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        print(f"Stage-0 probe failed: {exc}", file=sys.stderr)
        sys.exit(2)
