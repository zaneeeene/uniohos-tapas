#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Select reference modules from normal-boot load lists, without copying bytes.

The pinned tapas reference stores a full recovery-capable module collection in
vendor_ramdisk, but its normal modules.load selects only the early boot set.
vendor_dlkm supplies the subsequent set. system_dlkm's zram/zsmalloc are explicit
alternative builds of modules already selected from vendor_ramdisk, and must
not be added as simultaneous providers. This policy is intentionally specific
to the reviewed reference layout; new ambiguities or missing inputs fail closed.

This establishes a static hard-dependency selection, not runtime compatibility.
modules.softdep, aliases, device-triggered loading, and symbol CRC compatibility
require separate evaluation. Exit 0: selection complete; exit 2: unverifiable.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
PARTITIONS = ("vendor_ramdisk", "vendor_dlkm", "system_dlkm")
PREFIXES = {"vendor_ramdisk": "/lib/modules/", "vendor_dlkm": "/vendor/lib/modules/"}
SYSTEM_ALTERNATIVES = {
    "kernel/mm/zsmalloc.ko": "zsmalloc.ko",
    "kernel/drivers/block/zram/zram.ko": "zram.ko",
}


class SelectionError(ValueError):
    pass


def _relative(name):
    """Validate metadata paths before pathlib can normalize traversal away."""
    if (not name or "\\" in name or any(c.isspace() for c in name)
            or any(c in name for c in ("\0", ":")) or name.startswith("/")):
        raise SelectionError(f"invalid relative module path: {name!r}")
    if any(x in ("", ".", "..") for x in name.split("/")):
        raise SelectionError(f"non-canonical/escaping module path: {name!r}")
    if not name.endswith(".ko"):
        raise SelectionError(f"metadata module name must end in .ko: {name!r}")
    return name


def _logical(partition, name, *, dependency=False):
    if dependency and partition in PREFIXES:
        prefix = PREFIXES[partition]
        if not name.startswith(prefix):
            raise SelectionError(f"unexpected {partition} dependency prefix: {name!r}")
        name = name[len(prefix):]
    name = _relative(name)
    if partition == "system_dlkm":
        if name not in SYSTEM_ALTERNATIVES:
            raise SelectionError(f"unreviewed system_dlkm alternative: {name!r}")
        return SYSTEM_ALTERNATIVES[name]
    return name


def select_modules(root):
    """Inspect source metadata and return a deterministic selection report."""
    root = Path(root)
    report = dict(schema_version=1, status="unverifiable", selected=[], partitions={},
                  alternatives=[], errors=[], limitations=[
                      "Static normal-boot modules.load and modules.dep selection only.",
                      "Soft dependencies, aliases, device-triggered loading and runtime load order remain unverified.",
                      "Symbol provider and CRC compatibility must pass the separate vendor ABI gate.",
                  ])
    errors = report["errors"]
    if root.is_symlink() or not root.is_dir():
        errors.append(dict(code="invalid_module_root", path=str(root)))
        return report
    root = root.resolve()
    report["root"] = str(root)
    states = {}

    for part in PARTITIONS:
        base = root / part
        state = dict(base=base, inventory={}, loads=[], deps={}, metadata={}, duplicates=[])
        states[part] = state

        def error(code, **detail):
            errors.append(dict(code=code, partition=part, **detail))

        if base.is_symlink() or not base.is_dir():
            error("missing_partition_directory", path=str(base))
            continue
        # No symlink alias or compressed/uncompressed alternate is silently
        # chosen. Every logical module has exactly one actual source file.
        def walk_error(exc):
            error("unreadable_module_directory", detail=str(exc))

        for directory, dirs, files in os.walk(base, onerror=walk_error):
            dirs.sort()
            for name in dirs:
                p = Path(directory) / name
                if p.is_symlink():
                    error("symlink_directory", path=str(p))
            for name in sorted(files):
                p = Path(directory) / name
                if not name.endswith((".ko", ".ko.xz", ".ko.gz", ".ko.zst")):
                    continue
                try:
                    if p.is_symlink() or not p.is_file():
                        raise SelectionError("module must be a regular non-symlink file")
                    if p.stat().st_size == 0:
                        raise SelectionError("empty module file")
                    rel = p.relative_to(base).as_posix()
                    logical = rel.removesuffix(".xz").removesuffix(".gz").removesuffix(".zst")
                    _relative(logical)
                    if name.endswith(".zst"):
                        raise SelectionError("zstd modules are unsupported by the CRC gate")
                    if logical in state["inventory"]:
                        raise SelectionError(f"ambiguous compressed/uncompressed module: {logical}")
                    if not p.resolve().is_relative_to(root):
                        raise SelectionError("module escapes source root")
                    state["inventory"][logical] = p.resolve()
                except (OSError, SelectionError) as exc:
                    error("invalid_module_path", path=str(p), detail=str(exc))

        for metadata in ("modules.load", "modules.dep"):
            p = base / metadata
            try:
                if p.is_symlink() or not p.is_file():
                    raise SelectionError("metadata must be a regular non-symlink file")
                data = p.read_bytes()
                state["metadata"][metadata] = dict(path=str(p), sha256=hashlib.sha256(data).hexdigest())
                lines = data.decode("ascii").splitlines()
                for number, line in enumerate(lines, 1):
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    try:
                        if metadata == "modules.load":
                            state["loads"].append(_logical(part, line))
                        else:
                            if line.count(":") != 1:
                                raise SelectionError("dependency row needs exactly one colon")
                            name, rest = line.split(":", 1)
                            name = _logical(part, name, dependency=True)
                            if name in state["deps"]:
                                raise SelectionError(f"duplicate dependency row: {name}")
                            state["deps"][name] = [_logical(part, d, dependency=True) for d in rest.split()]
                    except SelectionError as exc:
                        error("malformed_metadata", file=metadata, line=number, detail=str(exc))
            except (OSError, UnicodeError, SelectionError) as exc:
                error("unreadable_metadata", file=metadata, detail=str(exc))

        if not state["loads"]:
            error("empty_load_list")
        requested = collections.Counter(state["loads"])
        state["duplicates"] = [dict(module=n, occurrences=c) for n, c in sorted(requested.items()) if c > 1]
        # Dependency closure is per partition, matching the scoped paths in
        # depmod's metadata. Cross-partition symbol dependencies are ABI-gated.
        closure, pending = set(), list(dict.fromkeys(state["loads"]))
        while pending:
            logical = pending.pop(0)
            if logical in closure:
                continue
            closure.add(logical)
            if logical not in state["inventory"]:
                error("missing_module", module=logical)
            if logical not in state["deps"]:
                error("missing_dependency_coverage", module=logical)
            else:
                pending.extend(state["deps"][logical])
        state["closure"] = closure
        # Unselected recovery-only rows do not become providers. Still reject
        # incomplete dependency metadata instead of overlooking a broken source.
        for logical, deps in state["deps"].items():
            for dep in [logical, *deps]:
                if dep not in state["inventory"]:
                    error("dependency_target_missing", source=logical, module=dep)
        report["partitions"][part] = dict(
            metadata=state["metadata"], available_modules=len(state["inventory"]),
            load_requests=len(state["loads"]), unique_load_requests=len(requested),
            repeated_load_requests=state["duplicates"], closure_modules=len(closure),
            dependency_added=sorted(closure - set(state["loads"])),
            unselected_modules=sorted(set(state["inventory"]) - closure),
        )

    selected_by_name = {}
    candidates = []
    for part in ("vendor_ramdisk", "vendor_dlkm"):
        state = states[part]
        for name in sorted(state.get("closure", [])):
            p = state["inventory"].get(name)
            if p is None:
                continue
            entry = dict(partition=part, logical_name=name, path=str(p),
                         requested_directly=name in state["loads"])
            candidates.append(entry)
            if name in selected_by_name:
                errors.append(dict(code="ambiguous_normal_provider", module=name,
                                   providers=[selected_by_name[name], entry]))
            else:
                selected_by_name[name] = entry

    system = states["system_dlkm"]
    expected = set(SYSTEM_ALTERNATIVES.values())
    if system.get("closure", set()) != expected or set(system["inventory"]) != expected:
        errors.append(dict(code="unreviewed_system_alternative_set", expected=sorted(expected),
                           actual=sorted(system.get("closure", [])), inventory=sorted(system["inventory"])))
    for name in sorted(expected):
        selected = selected_by_name.get(name)
        if not selected or selected["partition"] != "vendor_ramdisk":
            errors.append(dict(code="missing_early_system_alternative", module=name))
        else:
            report["alternatives"].append(dict(
                module=name, selected=selected["path"],
                excluded=str(system["inventory"].get(name, "")),
                reason="normal early-boot load list already requests the vendor_ramdisk build; system_dlkm is an alternative, not a simultaneous provider",
            ))
    report["candidate_count"] = len(candidates)
    if not errors:
        report["selected"] = candidates
        report["status"] = "selected"
    return report


def _output_path(value):
    path = Path(value).resolve()
    if not any(path.is_relative_to(REPO_ROOT / name) for name in ("out", "dist")):
        raise SelectionError("outputs must be inside this checkout's out/ or dist/")
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", required=True, help="locked modules repository's modules/ directory")
    ap.add_argument("--paths", required=True, help="selected absolute paths, one per line (out/ or dist/)")
    ap.add_argument("--report", required=True, help="selection JSON (out/ or dist/)")
    args = ap.parse_args(argv)
    try:
        paths, output = _output_path(args.paths), _output_path(args.report)
        if paths == output:
            raise SelectionError("path manifest and report need different files")
        report = select_modules(args.root)
        paths.parent.mkdir(parents=True, exist_ok=True)
        output.parent.mkdir(parents=True, exist_ok=True)
        # A failed selection clears the path list, so stale successes cannot
        # feed a later ABI gate. Only diagnostic metadata is retained.
        paths.write_text("".join(m["path"] + "\n" for m in report["selected"]), encoding="utf-8")
        output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except (OSError, SelectionError) as exc:
        print(f"reference module selection failed: {exc}", file=sys.stderr)
        return 2
    print(f"Reference module selection {report['status']}: {len(report['selected'])} modules, "
          f"{len(report['errors'])} errors; vendor bytes remain in their source checkout")
    return 0 if report["status"] == "selected" else 2


if __name__ == "__main__":
    sys.exit(main())
