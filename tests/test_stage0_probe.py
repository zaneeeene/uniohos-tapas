# SPDX-License-Identifier: Apache-2.0
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    spec = importlib.util.spec_from_file_location("stage0_probe", ROOT / "scripts/probe_stage0.py")
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
finally:
    sys.path.pop(0)


class Stage0ProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (ROOT / "out").mkdir(exist_ok=True)
        cls.build = tempfile.TemporaryDirectory(prefix="stage0-integration-", dir=ROOT / "out")
        cls.addClassCleanup(cls.build.cleanup)
        cls.policy, cls.provenance = probe.build_policy(cls.build.name)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="stage0-inputs-", dir=ROOT / "out")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / "kernel.config"
        self.config.write_text("".join(s + "=y\n" for s in probe.REQUIRED_CONFIG))
        self.manifest = dict(schema_version=1, description="Synthetic policy fixture; no real hardware",
            modules=[dict(name="fake_bus", dependencies=[]),
                     dict(name="fake_storage", dependencies=["fake_bus"]),
                     dict(name="fake_usb", dependencies=["fake_bus"])],
            required=["fake_storage", "fake_usb"])

    def run_probe(self, cmdline=b"androidboot.slot_suffix=_b", bootconfig=b"", manifest=None):
        data = json.dumps(self.manifest if manifest is None else manifest).encode()
        return probe.probe(cmdline, bootconfig, data, self.config, self.policy)

    def test_compiled_policy_accepts_explicit_slot_and_dependency_order_only(self):
        report = self.run_probe(bootconfig=b'androidboot.slot = "b"\n')
        self.assertEqual(report["status"], "policy-inputs-accepted")
        self.assertEqual(report["slot"]["active_slot"], "_b")
        self.assertEqual(report["module_plan"]["order"], ["fake_bus", "fake_storage", "fake_usb"])
        self.assertEqual(report["blockers"], [])
        for field in ("module_loading_performed", "device_io_performed", "handoff_performed",
                      "physical_boot_tested", "kernel_vendor_abi_verified", "boot_image_assembled"):
            self.assertIs(report[field], False)
        self.assertEqual(len(report["inputs"]["module_manifest_sha256"]), 64)

    def test_conflicting_missing_and_malformed_slots_block_without_leaking_text(self):
        for cmdline, bootconfig, expected in (
            (b"serialno=private-test-value androidboot.slot_suffix=_a", b"androidboot.slot=b", "conflict"),
            (b"console=tty0", b"", "missing"),
            (b"androidboot.slot_suffix=_b\x00", b"", "invalid"),
            (b"androidboot.slot=b androidboot.slot=b", b"", "duplicate"),
        ):
            with self.subTest(expected=expected):
                report = self.run_probe(cmdline, bootconfig)
                self.assertEqual(report["status"], "blocked")
                self.assertEqual(report["slot"]["status"], expected)
                self.assertIsNone(report["slot"]["active_slot"])
                self.assertNotIn("private-test-value", json.dumps(report))

    def test_missing_manifest_providers_and_seeds_are_explicit_failures(self):
        for row in (dict(name="fake_storage", dependencies=["absent_bus"]),):
            self.manifest["modules"][1] = row
            report = self.run_probe()
            self.assertEqual(report["module_plan"]["status"], "invalid-manifest")
            self.assertEqual(report["module_plan"]["order"], [])
            self.assertEqual(report["status"], "blocked")
        self.manifest["modules"][1]["dependencies"] = ["fake_bus"]
        self.manifest["required"] = ["absent_early_module"]
        self.assertIn("absent_early_module", self.run_probe()["module_plan"]["detail"])

    def test_compiled_graph_rejects_unreachable_cycles_and_normalized_collisions(self):
        self.manifest["modules"] += [dict(name="fake_unused", dependencies=["fake_unused"])]
        report = self.run_probe()
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["module_plan"]["order"], [])
        self.assertNotEqual(report["module_plan"]["status"], "invalid-manifest")
        self.manifest["modules"][-1] = dict(name="fake-bus", dependencies=[])
        report = self.run_probe()
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["module_plan"]["order"], [])

    def test_config_needs_builtin_basics_and_reports_disabled_devtmpfs(self):
        self.config.write_text("CONFIG_MODULES=y\nCONFIG_PROC_FS=y\nCONFIG_SYSFS=y\n"
                               "# CONFIG_DEVTMPFS is not set\n")
        report = self.run_probe()
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["blockers"], ["CONFIG_DEVTMPFS-not-built-in"])
        self.config.write_text("CONFIG_MODULES=y\nCONFIG_MODULES=y\n")
        self.assertIn("invalid-kernel-config", self.run_probe()["blockers"])

    def test_acquired_config_snapshot_controls_the_observation(self):
        snapshot = self.config.read_bytes()
        self.config.write_text("CONFIG_MODULES=invalid\n")
        report = probe.probe(b"androidboot.slot=a", b"", json.dumps(self.manifest).encode(),
                             self.config, self.policy, config_bytes=snapshot)
        self.assertEqual(report["status"], "policy-inputs-accepted")
        self.assertEqual(report["inputs"]["kernel_config_sha256"], probe.digest(snapshot))
        self.assertEqual(report["kernel_config"]["config"], str(self.config.resolve()))

    def test_manifest_rejects_duplicate_json_keys_and_unreviewed_schema(self):
        for data in (b'{"schema_version": 1, "schema_version": 1}',
                     b'{"schema_version": true}', b'[]', b'{bad json'):
            with self.subTest(data=data):
                report = probe.probe(b"androidboot.slot=b", b"", data, self.config, self.policy)
                self.assertEqual(report["status"], "blocked")
                self.assertEqual(report["module_plan"]["order"], [])
        self.manifest["skip_checks"] = True
        self.assertEqual(self.run_probe()["module_plan"]["status"], "invalid-manifest")

    def test_cli_reports_exact_inputs_and_clears_stale_output_on_failed_read(self):
        paths = [self.root / n for n in ("cmdline.txt", "bootconfig.txt", "manifest.json")]
        for path, data in zip(paths, (b"androidboot.slot=b", b"", json.dumps(self.manifest).encode())):
            path.write_bytes(data)
        output = self.root / "probe.json"
        args = ["--cmdline", str(paths[0]), "--bootconfig", str(paths[1]),
                "--manifest", str(paths[2]), "--kernel-config", str(self.config),
                "--report", str(output)]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(probe.main(args), 0)
        report = json.loads(output.read_text())
        self.assertEqual(report["inputs"]["cmdline_sha256"], probe.digest(paths[0].read_bytes()))
        self.assertEqual(len(report["compiled_policy"]["sources"]), 4)
        paths[0].write_bytes(b"x" * 65537)
        with self.assertRaises(ValueError):
            probe.main(args)
        self.assertFalse(output.exists())
        args[-1] = str(ROOT / "tracked-probe.json")
        with self.assertRaises(ValueError):
            probe.main(args)


if __name__ == "__main__":
    unittest.main()
