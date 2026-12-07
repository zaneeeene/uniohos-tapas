# SPDX-License-Identifier: Apache-2.0
"""Synthetic ELF module fixtures exercise CRC provenance and failure closure."""
import importlib.util
import gzip
import json
import lzma
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_vendor_abi.py"
spec = importlib.util.spec_from_file_location("vendor_abi", SCRIPT)
abi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(abi)


def module_blob(imports=(), versions=None, exports=None, *, extended=False):
    """Real ELF64 ET_REL bytes; export CRCs use Android's SHN_ABS layout."""
    versions = {"module_layout": 0x101, **(versions or {})}
    exports = exports or {}
    sections = [("", 0, b"", 0, 0)]
    if extended:
        sections.extend([("__version_ext_crcs", 1, b"".join(struct.pack("<I", c) for c in versions.values()), 0, 0),
                         ("__version_ext_names", 1, b"".join(n.encode() + b"\0" for n in versions), 0, 0)])
    else:
        sections.append(("__versions", 1, b"".join(struct.pack("<Q", c) + n.encode().ljust(56, b"\0")
                                                  for n, c in versions.items()), 0, 0))
    export_indexes = {}
    for name in exports:
        export_indexes[name] = len(sections)
        sections.append(("___ksymtab+" + name, 1, b"\0" * 12, 0, 0))
    strings = bytearray(b"\0")
    symbols = bytearray(b"\0" * 24)

    def symbol(name, idx, value=0, bind=1):
        off = len(strings)
        strings.extend(name.encode() + b"\0")
        symbols.extend(struct.pack("<IBBHQQ", off, bind << 4, 0, idx, value, 0))

    for name in imports:
        symbol(name, 0)
    for name, crc in exports.items():
        symbol("__ksymtab_" + name, export_indexes[name], bind=0)
        if crc is not None:
            symbol("__crc_" + name, 0xfff1, crc)
    stridx = len(sections)
    sections.append((".strtab", 3, bytes(strings), 0, 0))
    sections.append((".symtab", 2, bytes(symbols), stridx, 24))
    shstridx = len(sections)
    names = bytearray(b"\0")
    offsets = [0]
    for name, *_ in sections[1:]:
        offsets.append(len(names)); names.extend(name.encode() + b"\0")
    offsets.append(len(names)); names.extend(b".shstrtab\0")
    sections.append((".shstrtab", 3, bytes(names), 0, 0))
    data = bytearray(b"\0" * 64)
    headers = []
    for i, (_, kind, payload, link, entsize) in enumerate(sections):
        off = len(data)
        data.extend(payload)
        headers.append(struct.pack("<IIQQQQIIQQ", offsets[i], kind, 0, 0, off, len(payload), link, 0, 1, entsize))
    shoff = len(data)
    data.extend(b"".join(headers))
    data[:16] = b"\x7fELF\x02\x01\x01" + b"\0" * 9
    struct.pack_into("<HHIQQQIHHHHHH", data, 16, 1, 183, 1, 0, 0, shoff, 0, 64, 0, 0, 64, len(sections), shstridx)
    return bytes(data)


class VendorAbiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.mods = self.root / "modules"
        self.mods.mkdir()
        self.symvers = self.root / "Module.symvers"
        self.symvers.write_text("0x00000101\tmodule_layout\tvmlinux\tEXPORT_SYMBOL\n"
                                "0x00000202\tkernel_api\tvmlinux\tEXPORT_SYMBOL\n")

    def module(self, name, **kwargs):
        p = self.mods / (name + ".ko")
        p.write_bytes(module_blob(**kwargs))
        return p

    def run_gate(self):
        return abi.check(self.symvers, [self.mods])

    def codes(self, report):
        return {f["code"] for f in report["findings"]}

    def test_kernel_crc_match_and_mismatch(self):
        p = self.module("consumer", imports=["kernel_api"], versions={"kernel_api": 0x202})
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 0, r)
        self.assertEqual(r["summary"]["checked_references"], 2)
        p.write_bytes(module_blob(imports=["kernel_api"], versions={"kernel_api": 0x203}))
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 1)
        self.assertIn("crc_mismatch", self.codes(r))

    def test_strong_import_without_crc_is_unverifiable(self):
        self.module("consumer", imports=["kernel_api"])
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 2)
        self.assertIn("missing_import_crc", self.codes(r))

    def test_peer_provider_uses_absolute_export_crc_not_its_imports(self):
        self.module("provider", imports=["kernel_api"], versions={"kernel_api": 0x202}, exports={"peer_api": 0x303})
        self.module("consumer", imports=["peer_api"], versions={"peer_api": 0x303}, extended=True)
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 0, r)
        ref = next(x for x in r["references"] if x["symbol"] == "peer_api")
        self.assertTrue(ref["providers"][0]["source"].endswith("provider.ko"))
        self.assertEqual(ref["providers"][0]["crc_source"], "SHN_ABS __crc_ symbol")

    def test_peer_mismatch_missing_export_crc_and_conflicting_providers(self):
        self.module("provider", exports={"peer_api": 0x303})
        self.module("consumer", imports=["peer_api"], versions={"peer_api": 0x304})
        self.assertIn("crc_mismatch", self.codes(self.run_gate()))
        self.module("provider", exports={"peer_api": None})
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 2)
        self.assertTrue({"unknown_export_crc", "missing_provider_crc"} <= self.codes(r))
        self.module("provider", exports={"peer_api": 0x303})
        self.module("conflict", exports={"peer_api": 0x304})
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 1)
        self.assertEqual(len(r["provider_conflicts"]), 1)

    def test_missing_provider_is_reported_not_silently_skipped(self):
        self.module("consumer", imports=["absent"], versions={"absent": 0x303})
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 1)
        self.assertIn("missing_provider", self.codes(r))

    def test_partial_inventory_never_passes_or_hides_observed_crc_mismatch(self):
        self.module("consumer", imports=["kernel_api", "early_provider"],
                    versions={"kernel_api": 0x202, "early_provider": 0x303})
        r = abi.check(self.symvers, [self.mods], partial_providers=True)
        self.assertEqual(r["exit_code"], 2)
        self.assertTrue(r["provider_inventory_declared_partial"])
        missing = [f for f in r["findings"] if f["code"] == "missing_provider"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["kind"], "unknown")
        self.symvers.write_text("0x00000101\tmodule_layout\tvmlinux\tEXPORT_SYMBOL\n"
                                "0x00000203\tkernel_api\tvmlinux\tEXPORT_SYMBOL\n")
        r = abi.check(self.symvers, [self.mods], partial_providers=True)
        self.assertEqual(r["exit_code"], 1)
        self.assertIn("crc_mismatch", self.codes(r))

    def test_importer_versions_cannot_provide_another_modules_symbol(self):
        self.module("first", imports=["absent"], versions={"absent": 0x303})
        self.module("second", imports=["absent"], versions={"absent": 0x303})
        r = self.run_gate()
        self.assertEqual(sum(f["code"] == "missing_provider" for f in r["findings"]), 2)

    def test_empty_missing_malformed_and_zero_checked_inputs_never_pass(self):
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 2)
        self.assertIn("zero_checked_references", self.codes(r))
        (self.mods / "broken.ko").write_bytes(b"not ELF")
        r = self.run_gate()
        self.assertIn("invalid_module", self.codes(r))
        self.symvers.unlink()
        r = self.run_gate()
        self.assertIn("unreadable_symvers", self.codes(r))
        self.assertEqual(r["exit_code"], 2)
        self.assertFalse(r["passed"])

    def test_truncated_and_duplicate_versions_are_refused(self):
        data = module_blob(imports=["kernel_api"], versions={"kernel_api": 0x202})
        p = self.mods / "truncated.ko"
        p.write_bytes(data[:-1])
        self.assertIn("invalid_module", self.codes(self.run_gate()))
        # Corrupt __versions sh_size while retaining a well-framed ELF file.
        data = bytearray(data)
        shoff = struct.unpack_from("<Q", data, 40)[0]
        struct.pack_into("<Q", data, shoff + 64 + 32, 127)
        p.write_bytes(data)
        self.assertIn("invalid_module", self.codes(self.run_gate()))
        data = module_blob(imports=["kernel_api"], versions={"kernel_api": 0x202})
        # Replace kernel_api's version name with module_layout, leaving two
        # conflicting records rather than silently taking the last dictionary value.
        data = data.replace(b"kernel_api" + b"\0" * 46, b"module_layout" + b"\0" * 43, 1)
        p.write_bytes(data)
        self.assertIn("invalid_module", self.codes(self.run_gate()))

    def test_compressed_module_provider_and_consumer(self):
        provider = self.mods / "provider.ko.xz"
        provider.write_bytes(lzma.compress(module_blob(exports={"peer_api": 0x303})))
        consumer = self.mods / "consumer.ko.gz"
        consumer.write_bytes(gzip.compress(module_blob(imports=["peer_api"], versions={"peer_api": 0x303})))
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 0, r)
        self.assertEqual({m["encoding"] for m in r["modules"]}, {"xz", "gzip"})
        consumer.write_bytes(b"invalid gzip")
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 2)
        self.assertIn("invalid_module", self.codes(r))

    def test_missing_symvers_with_real_references_is_unverifiable(self):
        self.module("consumer", imports=["kernel_api"], versions={"kernel_api": 0x202})
        self.symvers.unlink()
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 2)
        self.assertIn("missing_provider", self.codes(r))

    def test_conflicting_kernel_rows_and_malformed_symvers_fail(self):
        self.module("consumer", imports=["kernel_api"], versions={"kernel_api": 0x202})
        with self.symvers.open("a") as f:
            f.write("0x00000404\tkernel_api\tvmlinux\tEXPORT_SYMBOL\n")
            f.write("not a Module.symvers row\n")
        r = self.run_gate()
        self.assertEqual(r["exit_code"], 1)
        self.assertTrue({"conflicting_providers", "malformed_symvers_row"} <= self.codes(r))

    def test_non_vmlinux_symvers_row_is_not_a_loaded_provider(self):
        with self.symvers.open("a") as f:
            f.write("0x00000303\tghost\tdrivers/not_supplied\tEXPORT_SYMBOL\n")
        self.module("consumer", imports=["ghost"], versions={"ghost": 0x303})
        r = self.run_gate()
        self.assertEqual(r["ignored_non_vmlinux_rows"], 1)
        self.assertIn("missing_provider", self.codes(r))

    def test_cli_writes_json_for_failed_gate(self):
        out = self.root / "report.json"
        result = subprocess.run([sys.executable, str(SCRIPT), "--symvers", str(self.symvers),
                                 "--modules", str(self.mods), "--report", str(out)], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(out.read_text())["status"], "unverifiable")


if __name__ == "__main__":
    unittest.main()
