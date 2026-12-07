#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Offline AArch64 module CRC gate. No module is loaded or executed.

Only vmlinux rows from the built Module.symvers and exports observed in the
supplied .ko files are providers. An importer's __versions is NEVER treated
as an export table. In particular, Android 5.15 modules often expose export
CRCs through SHN_ABS __crc_* symbols, not data in __kcrctab.

Exit 0: every reference checked and compatible; 1: observed incompatibility;
2: incomplete/unverifiable inputs. When both problems occur, exit 1 takes
precedence, and the report still contains every unknown. This gate checks
symbol CRC compatibility only: it does not prove vermagic, signature, load
order, licensing, CFI, runtime correctness, or full device compatibility.
"""
from __future__ import annotations

import argparse
import contextlib
import gzip
import hashlib
import json
import lzma
import mmap
import os
import re
import struct
import sys
import tempfile
from pathlib import Path


class InvalidModule(ValueError):
    """Unsupported or structurally invalid module; cannot verify it."""


def crc_hex(value):
    return None if value is None else f"0x{value:08x}"


class Module:
    """Strict reader for ELF64 LE AArch64 ET_REL, old and extended versions.

    This deliberately does not reuse the pinned SDK's permissive KoElf:
    KoElf truncates malformed version tables and does not read SHN_ABS CRCs.
    Unsupported export CRC layouts remain explicit unknowns.
    """

    def __init__(self, path):
        self.path = str(path)
        self.issues = []
        self.sections = []
        self.symbols = []
        # Some real vendor WLAN modules have >700 MiB of debug information.
        # Map uncompressed files and only copy the metadata sections we use.
        # Compressed inputs are decoded in bounded chunks to an anonymous temp
        # file, so a .ko.xz does not require a giant Python bytes allocation.
        limit = 2 * 1024 * 1024 * 1024
        try:
            with contextlib.ExitStack() as stack:
                source = stack.enter_context(Path(path).open("rb"))
                if os.fstat(source.fileno()).st_size > limit:
                    raise InvalidModule("module exceeds 2 GiB parser limit")
                digest = hashlib.sha256()
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
                self.sha256 = digest.hexdigest()
                source.seek(0)
                self.encoding = "elf"
                if self.path.endswith((".ko.xz", ".ko.gz")):
                    self.encoding = "xz" if self.path.endswith(".xz") else "gzip"
                    decoded = stack.enter_context(lzma.LZMAFile(source) if self.encoding == "xz"
                                                  else gzip.GzipFile(fileobj=source))
                    target = stack.enter_context(tempfile.TemporaryFile())
                    size, digest = 0, hashlib.sha256()
                    while chunk := decoded.read(1024 * 1024):
                        size += len(chunk)
                        if size > limit:
                            raise InvalidModule("decoded module exceeds 2 GiB parser limit")
                        digest.update(chunk)
                        target.write(chunk)
                    target.flush()
                    self.elf_sha256 = digest.hexdigest()
                else:
                    target = source
                    self.elf_sha256 = self.sha256
                if os.fstat(target.fileno()).st_size < 64:
                    raise InvalidModule("file too short for ELF header")
                self.blob = stack.enter_context(mmap.mmap(target.fileno(), 0, access=mmap.ACCESS_READ))
                self._parse_elf()
                self.imports = {s["name"] for s in self.symbols
                                if s["index"] == 0 and s["bind"] == 1 and s["name"]}
                self.undefined = {s["name"] for s in self.symbols
                                  if s["index"] == 0 and s["name"]}
                self.versions = self._versions()
                self.exports = self._exports()
        except (OSError, EOFError, lzma.LZMAError) as exc:
            raise InvalidModule(f"cannot read/decode module: {exc}") from exc
        finally:
            self.blob = None  # mapped file is released by ExitStack

    def _slice(self, start, size, context):
        self._range(start, size, context)
        return self.blob[start:start + size]

    def _range(self, start, size, context):
        if start < 0 or size < 0 or start + size > len(self.blob):
            raise InvalidModule(f"{context} outside file")

    @staticmethod
    def _string(data, offset, context):
        end = data.find(b"\0", offset)
        if offset < 0 or offset >= len(data) or end < 0:
            raise InvalidModule(f"invalid/unterminated {context}")
        try:
            return data[offset:end].decode("ascii")
        except UnicodeDecodeError as exc:
            raise InvalidModule(f"non-ASCII {context}") from exc

    def _parse_elf(self):
        b = self.blob
        if len(b) < 64 or b[:7] != b"\x7fELF\x02\x01\x01":
            raise InvalidModule("requires ELF64 little-endian version 1")
        h = struct.unpack_from("<HHIQQQIHHHHHH", b, 16)
        typ, machine, version, _, _, shoff, _, ehsize, _, _, shsize, count, stridx = h
        if (typ, machine, version, ehsize, shsize) != (1, 183, 1, 64, 64):
            raise InvalidModule("requires AArch64 ET_REL with standard ELF64 headers")
        if not count or stridx == 0xffff:
            raise InvalidModule("extended/absent section indexes are unsupported")
        self._range(shoff, count * shsize, "section table")
        for i in range(count):
            n, t, flags, _, off, size, link, info, _, entsize = struct.unpack_from(
                "<IIQQQQIIQQ", b, shoff + i * shsize)
            if flags & 0x800:  # SHF_COMPRESSED; compressed tables need decoding.
                raise InvalidModule("compressed ELF sections are unsupported")
            if t != 8:  # SHT_NOBITS has no file payload.
                self._range(off, size, f"section {i}")
            self.sections.append(dict(name_offset=n, type=t, off=off, size=size,
                                      link=link, info=info, entsize=entsize))
        if stridx >= count or self.sections[stridx]["type"] != 3:
            raise InvalidModule("invalid section-name string table")
        names = self._section_data(self.sections[stridx])
        for s in self.sections:
            s["name"] = self._string(names, s["name_offset"], "section name")
        symtabs = [s for s in self.sections if s["type"] == 2]
        if len(symtabs) != 1:
            raise InvalidModule("requires exactly one complete symbol table")
        st = symtabs[0]
        if (st["entsize"] != 24 or st["size"] % 24 or not st["size"]
                or st["link"] >= count or self.sections[st["link"]]["type"] != 3):
            raise InvalidModule("malformed symbol table")
        strings = self._section_data(self.sections[st["link"]])
        for pos in range(st["off"], st["off"] + st["size"], 24):
            n, info, _, idx, val, size = struct.unpack_from("<IBBHQQ", b, pos)
            if idx == 0xffff or (idx < 0xff00 and idx >= count):
                raise InvalidModule("unsupported/invalid symbol section index")
            self.symbols.append(dict(name=self._string(strings, n, "symbol name"),
                                     bind=info >> 4, index=idx, value=val, size=size))
        # Retain relocation locations: raw relocated __kcrctab words are NOT CRCs.
        self.relocations = {}
        for s in self.sections:
            if s["type"] not in (4, 9):
                continue
            size = 24 if s["type"] == 4 else 16
            if (s["entsize"] != size or s["size"] % size or s["info"] >= count
                    or s["link"] != self.sections.index(st)):
                raise InvalidModule("malformed relocation table")
            for pos in range(s["off"], s["off"] + s["size"], size):
                off, info = struct.unpack_from("<QQ", b, pos)
                if info >> 32 >= len(self.symbols):
                    raise InvalidModule("relocation references invalid symbol")
                self.relocations.setdefault(s["info"], []).append(off)

    def _section_data(self, section):
        if section["type"] == 8:
            raise InvalidModule("metadata in SHT_NOBITS section")
        return self._slice(section["off"], section["size"], "section payload")

    def _data(self, name):
        sections = [s for s in self.sections if s["name"] == name]
        if len(sections) > 1:
            raise InvalidModule(f"duplicate {name} sections")
        return None if not sections else self._section_data(sections[0])

    def _versions(self):
        old = self._data("__versions")
        crcs, names = self._data("__version_ext_crcs"), self._data("__version_ext_names")
        entries = []
        if (crcs is None) != (names is None):
            raise InvalidModule("incomplete extended version table")
        if crcs is not None:
            if old:
                raise InvalidModule("both old and extended version tables present")
            if len(crcs) % 4 or (names and not names.endswith(b"\0")):
                raise InvalidModule("truncated extended version table")
            encoded = names.split(b"\0")[:-1] if names else []
            if len(encoded) != len(crcs) // 4:
                raise InvalidModule("extended CRC/name counts differ")
            for i, name in enumerate(encoded):
                try:
                    entries.append((name.decode("ascii"), struct.unpack_from("<I", crcs, i * 4)[0]))
                except UnicodeDecodeError as exc:
                    raise InvalidModule("non-ASCII version symbol") from exc
        elif old is not None:
            if len(old) % 64:
                raise InvalidModule("truncated __versions table")
            for pos in range(0, len(old), 64):
                crc = struct.unpack_from("<Q", old, pos)[0]
                if crc > 0xffffffff:
                    raise InvalidModule("CRC exceeds 32 bits")
                entries.append((self._string(old[pos + 8:pos + 64], 0, "version symbol"), crc))
        out = {}
        for name, crc in entries:
            if not name or name in out:
                raise InvalidModule("empty/duplicate version symbol")
            out[name] = crc
        return out

    def _exports(self):
        declared = set()
        crc_symbols = {}
        for s in self.symbols:
            if s["name"].startswith("__crc_") and s["index"] != 0:
                crc_symbols.setdefault(s["name"][6:], []).append(s)
            if not 0 < s["index"] < len(self.sections):
                continue
            section = self.sections[s["index"]]["name"]
            if not (section.startswith("___ksymtab+") or section.startswith("___ksymtab_gpl+")
                    or section in ("__ksymtab", "__ksymtab_gpl")):
                continue
            for prefix in ("__ksymtab_gpl_", "__ksymtab_"):
                if s["name"].startswith(prefix) and s["name"][len(prefix):]:
                    declared.add(s["name"][len(prefix):])
                    break
        out = {}
        for name in sorted(declared):
            candidates = []
            for s in crc_symbols.get(name, []):
                if s["index"] == 0xfff1:  # SHN_ABS: actual CRC, NOT an address.
                    if s["value"] <= 0xffffffff:
                        candidates.append((s["value"], "SHN_ABS __crc_ symbol"))
                elif s["index"] < len(self.sections):
                    sec = self.sections[s["index"]]
                    if sec["name"] not in ("__kcrctab", "__kcrctab_gpl") and not sec["name"].startswith("___kcrctab"):
                        continue
                    off = s["value"]
                    relocated = any(off - 7 <= r < off + 4
                                    for r in self.relocations.get(s["index"], []))
                    if not relocated and off + 4 <= sec["size"]:
                        candidates.append((struct.unpack_from("<I", self._section_data(sec), off)[0],
                                           "unrelocated __kcrctab word"))
            values = {crc for crc, _ in candidates}
            if len(values) == 1:
                out[name] = dict(crc=candidates[0][0], crc_source=candidates[0][1])
            else:
                out[name] = dict(crc=None, crc_source=None)
                self.issues.append(dict(code="conflicting_export_crc" if len(values) > 1 else "unknown_export_crc",
                                        symbol=name, detail="export CRC cannot be read unambiguously"))
        return out


def check(symvers_path, module_roots, *, partial_providers=False):
    """Return a complete JSON-serializable report, including failed inputs."""
    report = dict(schema_version=1, status="unverifiable", passed=False, scope="symbol-crc-only",
                  symvers=dict(path=str(symvers_path)), module_inputs=[str(p) for p in module_roots],
                  modules=[], references=[], findings=[], provider_conflicts=[],
                  ignored_non_vmlinux_rows=0, provider_inventory_declared_partial=partial_providers)
    findings = report["findings"]

    def finding(kind, code, **fields):
        findings.append(dict(kind=kind, code=code, **fields))

    if partial_providers:
        finding("unknown", "partial_provider_inventory",
                detail="Caller declared missing provider inputs; provider absence cannot establish incompatibility")

    providers = {}

    def provide(symbol, provider):
        rows = providers.setdefault(symbol, [])
        if provider not in rows:
            rows.append(provider)

    try:
        raw = Path(symvers_path).read_bytes()
        report["symvers"]["sha256"] = hashlib.sha256(raw).hexdigest()
        lines = raw.decode("ascii").splitlines()
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            cols = line.split()
            if (len(cols) not in (4, 5) or not re.fullmatch(r"0x[0-9a-fA-F]{1,8}", cols[0])
                    or cols[3] not in ("EXPORT_SYMBOL", "EXPORT_SYMBOL_GPL",
                                       "EXPORT_UNUSED_SYMBOL", "EXPORT_UNUSED_SYMBOL_GPL",
                                       "EXPORT_SYMBOL_GPL_FUTURE")):
                finding("unknown", "malformed_symvers_row", line=number, text=line)
                continue
            crc, symbol, owner, export_type = cols[:4]
            if owner != "vmlinux":
                report["ignored_non_vmlinux_rows"] += 1
                continue
            # Exact duplicate rows are harmless, but conflicting CRC/type/ns is not.
            provide(symbol, dict(kind="kernel", owner="vmlinux", crc=int(crc, 16),
                                 export_type=export_type, namespace=cols[4] if len(cols) == 5 else "",
                                 source=str(symvers_path)))
    except (OSError, UnicodeError) as exc:
        finding("unknown", "unreadable_symvers", path=str(symvers_path), detail=str(exc))
    if not providers:
        finding("unknown", "no_kernel_exports", detail="Module.symvers has no valid vmlinux exports")

    paths = set()
    if not module_roots:
        finding("unknown", "no_module_inputs")
    for root in module_roots:
        root = Path(root)
        found = 0
        try:
            if root.is_file():
                candidates = [root]
            elif root.is_dir():
                candidates = []
                def walk_error(exc):
                    finding("unknown", "module_directory_unreadable", path=str(root), detail=str(exc))
                for directory, dirs, files in os.walk(root, onerror=walk_error):
                    dirs.sort()
                    candidates.extend(Path(directory) / n for n in sorted(files)
                                      if n.endswith((".ko", ".ko.xz", ".ko.gz", ".ko.zst")))
            else:
                finding("unknown", "missing_module_input", path=str(root))
                continue
            for path in candidates:
                if not path.name.endswith((".ko", ".ko.xz", ".ko.gz")):
                    finding("unknown", "unsupported_module_format", path=str(path))
                    continue
                paths.add(path.resolve(strict=True))
                found += 1
            if not found:
                finding("unknown", "no_modules_in_input", path=str(root))
        except OSError as exc:
            finding("unknown", "module_input_unreadable", path=str(root), detail=str(exc))

    modules = []
    for path in sorted(paths):
        try:
            module = Module(path)
            modules.append(module)
            report["modules"].append(dict(path=str(path), sha256=module.sha256,
                                           elf_sha256=module.elf_sha256, encoding=module.encoding,
                                           strong_imports=len(module.imports), version_entries=len(module.versions),
                                           exports=len(module.exports)))
            for issue in module.issues:
                finding("unknown", module=str(path), **issue)
            for symbol, export in module.exports.items():
                provide(symbol, dict(kind="module", owner=str(path), source=str(path),
                                     sha256=module.sha256, **export))
        except (OSError, ValueError, struct.error) as exc:
            finding("unknown", "invalid_module", module=str(path), detail=str(exc))

    for symbol, rows in sorted(providers.items()):
        if len(rows) > 1:
            conflict = dict(symbol=symbol, providers=[{**p, "crc": crc_hex(p["crc"])} for p in rows])
            report["provider_conflicts"].append(conflict)
            finding("incompatible", "conflicting_providers", **conflict)

    # An unreadable provider input prevents establishing provider absence.
    inventory_incomplete = any(f["kind"] == "unknown" and f["code"] not in
                               ("unknown_export_crc", "conflicting_export_crc") for f in findings)
    checked = 0
    for module in modules:
        # module_layout has an implicit modversions reference; never exempt it.
        for symbol in sorted(module.imports | set(module.versions) | {"module_layout"}):
            expected = module.versions.get(symbol)
            rows = [p for p in providers.get(symbol, []) if p["owner"] != module.path]
            reference = dict(module=module.path, symbol=symbol, expected_crc=crc_hex(expected),
                             providers=[{**p, "crc": crc_hex(p["crc"])} for p in rows], issues=[])
            report["references"].append(reference)

            def ref_issue(kind, code):
                reference["issues"].append(code)
                finding(kind, code, module=module.path, symbol=symbol,
                        expected_crc=crc_hex(expected), providers=reference["providers"])

            if symbol not in module.undefined and symbol != "module_layout":
                ref_issue("unknown", "version_without_import")
            if expected is None:
                ref_issue("unknown", "missing_import_crc")
            if not rows:
                ref_issue("unknown" if inventory_incomplete else "incompatible", "missing_provider")
            elif len(rows) > 1:
                ref_issue("incompatible", "ambiguous_provider")
            elif rows[0]["crc"] is None:
                ref_issue("unknown", "missing_provider_crc")
            elif expected is not None:
                checked += 1
                if expected != rows[0]["crc"]:
                    ref_issue("incompatible", "crc_mismatch")
            reference["status"] = "compatible" if not reference["issues"] else "failed"

    if not checked:
        finding("unknown", "zero_checked_references")
    report["summary"] = dict(modules_discovered=len(paths), modules_parsed=len(modules),
                             references=len(report["references"]), checked_references=checked,
                             incompatible=sum(f["kind"] == "incompatible" for f in findings),
                             unknown=sum(f["kind"] == "unknown" for f in findings))
    report["complete"] = not report["summary"]["unknown"]
    report["exit_code"] = 1 if report["summary"]["incompatible"] else 2 if findings else 0
    report["status"] = {0: "compatible", 1: "incompatible", 2: "unverifiable"}[report["exit_code"]]
    report["passed"] = report["exit_code"] == 0
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symvers", required=True, help="built kernel Module.symvers (only vmlinux rows provide symbols)")
    ap.add_argument("--modules", action="append", default=[], help="module file or directory; repeat for the full provider set")
    ap.add_argument("--partial-providers", action="store_true",
                    help="declare incomplete provider inputs; missing providers remain unknown and the gate cannot pass")
    ap.add_argument("--report", required=True, help="JSON report path")
    args = ap.parse_args(argv)
    report = check(args.symvers, args.modules, partial_providers=args.partial_providers)
    try:
        path = Path(args.report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"cannot write ABI report: {exc}", file=sys.stderr)
        return 2
    print(f"ABI {report['status']}: {report['summary']['checked_references']} CRC references checked; "
          f"{report['summary']['incompatible']} incompatibilities, {report['summary']['unknown']} unknowns")
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
