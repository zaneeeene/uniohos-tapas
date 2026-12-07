# SPDX-License-Identifier: Apache-2.0
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/audit_stage0_config.py"
spec = importlib.util.spec_from_file_location("stage0_config", SCRIPT)
config_audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config_audit)


class ConfigAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / "kernel.config"

    def test_capability_states_do_not_certify_runtime(self):
        self.config.write_text("CONFIG_MODULES=y\nCONFIG_USB_CONFIGFS=m\n"
                               "# CONFIG_USB_CONFIGFS_ACM is not set\n"
                               "CONFIG_USB_CONFIGFS_F_FS=n\nCONFIG_MODULES_TREE_LOOKUP=y\n")
        report = config_audit.audit(self.config)
        rows = {r["symbol"]: r for r in report["capabilities"]}
        self.assertEqual(rows["CONFIG_MODULES"]["state"], "built-in")
        self.assertEqual(rows["CONFIG_USB_CONFIGFS"]["state"], "matching-module-required")
        self.assertEqual(rows["CONFIG_USB_CONFIGFS_ACM"]["state"], "disabled")
        self.assertEqual(rows["CONFIG_USB_CONFIGFS_F_FS"]["value"], "n")
        self.assertEqual(rows["CONFIG_SYSFS"]["state"], "unknown")
        self.assertEqual(rows["CONFIG_USB_CONFIGFS"]["line"], 2)
        self.assertNotIn("passed", report)

    def test_duplicates_and_malformed_relevant_entries_are_refused(self):
        for text in ("CONFIG_MODULES=y\nCONFIG_MODULES=y\n",
                     "CONFIG_MODULES=y\n# CONFIG_MODULES is not set\n",
                     "CONFIG_MODULES=1\n", "# CONFIG_MODULES disabled\n",
                     "CONFIG_MODULES = y\n", "CONFIG_MODULES=\"y\"\n", "CONFIG_MODULES:y\n"):
            with self.subTest(text=text):
                self.config.write_text(text)
                with self.assertRaises(ValueError):
                    config_audit.audit(self.config)

    def test_cli_keeps_reports_generated_and_clears_stale_observations(self):
        self.config.write_text("CONFIG_MODULES=y\n")
        report = self.root / "out/audit.json"
        with patch.object(config_audit, "REPO_ROOT", self.root):
            args = ["--config", str(self.config), "--report", str(report)]
            self.assertEqual(config_audit.main(args), 0)
            self.assertEqual(json.loads(report.read_text())["kind"], "stage0-config-observations")
            self.config.write_text("CONFIG_MODULES=bad\n")
            self.assertEqual(config_audit.main(args), 2)
            self.assertFalse(report.exists())
            self.assertEqual(config_audit.main(["--config", str(self.config), "--report",
                                               str(self.root / "tracked.json")]), 2)


if __name__ == "__main__":
    unittest.main()
