# SPDX-License-Identifier: Apache-2.0
"""Selection-policy tests use tiny source fixtures, never vendor binaries."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/select_reference_modules.py"
spec = importlib.util.spec_from_file_location("reference_modules", SCRIPT)
selector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(selector)


class ReferenceModulesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sources = self.root / "modules"
        for part in selector.PARTITIONS:
            (self.sources / part).mkdir(parents=True)
        self.partition("vendor_ramdisk", ["early.ko", "zram.ko", "zsmalloc.ko"],
                       {"early.ko": [], "zram.ko": ["zsmalloc.ko"], "zsmalloc.ko": [], "recovery_only.ko": []})
        self.partition("vendor_dlkm", ["late.ko", "late.ko"], {"late.ko": ["peer.ko"], "peer.ko": []})
        self.partition("system_dlkm", list(selector.SYSTEM_ALTERNATIVES),
                       {"kernel/mm/zsmalloc.ko": [], "kernel/drivers/block/zram/zram.ko": ["kernel/mm/zsmalloc.ko"]})

    def partition(self, part, loads, deps):
        base = self.sources / part
        (base / "modules.load").write_text("\n".join(loads) + "\n")
        prefix = selector.PREFIXES.get(part, "")
        (base / "modules.dep").write_text("".join(prefix + name + ": " + " ".join(prefix + d for d in ds) + "\n"
                                                for name, ds in deps.items()))
        for name in deps:
            real = selector.SYSTEM_ALTERNATIVES[name] if part == "system_dlkm" else name
            (base / real).write_bytes(b"fixture; not executed")

    def run_selector(self):
        return selector.select_modules(self.sources)

    def codes(self, result):
        return {e["code"] for e in result["errors"]}

    def test_normal_closure_excludes_recovery_and_system_alternatives(self):
        r = self.run_selector()
        self.assertEqual(r["status"], "selected", r)
        self.assertEqual(len(r["selected"]), 5)
        self.assertFalse(any("recovery_only" in m["path"] or m["partition"] == "system_dlkm" for m in r["selected"]))
        self.assertEqual(r["partitions"]["vendor_dlkm"]["dependency_added"], ["peer.ko"])
        self.assertEqual(r["partitions"]["vendor_dlkm"]["repeated_load_requests"], [{"module": "late.ko", "occurrences": 2}])
        self.assertEqual(len(r["alternatives"]), 2)

    def test_missing_module_or_dependency_coverage_prevents_output(self):
        (self.sources / "vendor_dlkm/peer.ko").unlink()
        r = self.run_selector()
        self.assertEqual(r["status"], "unverifiable")
        self.assertIn("missing_module", self.codes(r))
        self.assertEqual(r["selected"], [])
        (self.sources / "vendor_dlkm/peer.ko").write_bytes(b"fixture")
        (self.sources / "vendor_dlkm/modules.dep").write_text("/vendor/lib/modules/late.ko:\n")
        # Explicitly requested module still needs its own depmod coverage.
        (self.sources / "vendor_dlkm/modules.load").write_text("late.ko\npeer.ko\n")
        self.assertIn("missing_dependency_coverage", self.codes(self.run_selector()))

    def test_escaping_load_and_dependency_paths_are_refused(self):
        (self.sources / "vendor_dlkm/modules.load").write_text("../early.ko\n")
        self.assertIn("malformed_metadata", self.codes(self.run_selector()))
        (self.sources / "vendor_dlkm/modules.load").write_text("late.ko\n")
        (self.sources / "vendor_dlkm/modules.dep").write_text("/vendor/lib/modules/late.ko: /lib/modules/early.ko\n")
        self.assertIn("malformed_metadata", self.codes(self.run_selector()))

    def test_ambiguous_compressed_and_duplicate_partition_providers_are_refused(self):
        (self.sources / "vendor_dlkm/late.ko.xz").write_bytes(b"fixture")
        self.assertIn("invalid_module_path", self.codes(self.run_selector()))
        (self.sources / "vendor_dlkm/late.ko.xz").unlink()
        self.partition("vendor_dlkm", ["early.ko"], {"early.ko": []})
        self.assertIn("ambiguous_normal_provider", self.codes(self.run_selector()))

    def test_compressed_only_module_resolves_from_plain_load_name(self):
        p = self.sources / "vendor_dlkm/late.ko"
        p.rename(p.with_name("late.ko.xz"))
        r = self.run_selector()
        self.assertEqual(r["status"], "selected", r)
        self.assertTrue(any(m["path"].endswith("late.ko.xz") for m in r["selected"]))

    def test_symlink_module_and_missing_metadata_are_refused(self):
        p = self.sources / "vendor_dlkm/late.ko"
        p.unlink()
        p.symlink_to(self.sources / "vendor_ramdisk/early.ko")
        self.assertIn("invalid_module_path", self.codes(self.run_selector()))
        (self.sources / "vendor_ramdisk/modules.load").unlink()
        self.assertIn("unreadable_metadata", self.codes(self.run_selector()))

    def test_unreviewed_system_alternative_is_not_silently_omitted(self):
        with (self.sources / "system_dlkm/modules.load").open("a") as f:
            f.write("kernel/new.ko\n")
        self.assertIn("malformed_metadata", self.codes(self.run_selector()))
        (self.sources / "vendor_ramdisk/modules.load").write_text("early.ko\n")
        self.assertIn("missing_early_system_alternative", self.codes(self.run_selector()))

    def test_cli_outputs_metadata_only_and_clears_failed_path_list(self):
        previous = selector.REPO_ROOT
        selector.REPO_ROOT = self.root
        self.addCleanup(setattr, selector, "REPO_ROOT", previous)
        paths, report = self.root / "out/selected.txt", self.root / "dist/selection.json"
        args = ["--root", str(self.sources), "--paths", str(paths), "--report", str(report)]
        self.assertEqual(selector.main(args), 0)
        self.assertEqual(len(paths.read_text().splitlines()), 5)
        (self.sources / "vendor_dlkm/modules.dep").unlink()
        self.assertEqual(selector.main(args), 2)
        self.assertEqual(paths.read_text(), "")
        self.assertFalse(any(p.suffix in (".ko", ".xz") for p in (self.root / "out").rglob("*")))
        with self.assertRaises(selector.SelectionError):
            selector._output_path(self.root / "untracked.txt")


if __name__ == "__main__":
    unittest.main()
