#!/usr/bin/env python3
"""Validate pins and the tapas recipe; this does not validate hardware."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    subprocess.run([sys.executable, "scripts/fetch_sources.py", "--verify-only"], cwd=ROOT, check=True)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "upstream/builder")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = [sys.executable, "-m", "uniohos_builder"]
    profile = "devices/xiaomi/tapas/device.yaml"
    subprocess.run(cmd + ["validate-device", profile, "--json"], cwd=ROOT, env=env, check=True)
    proc = subprocess.run(cmd + ["byof-plan", "--device", profile, "--dry-run", "--json"],
                          cwd=ROOT, env=env, check=True, capture_output=True, text=True)
    out = ROOT / "out"
    out.mkdir(exist_ok=True)
    plan = json.loads(proc.stdout)
    # Upstream labels an unset target_slot as non-A/B. A port investigation
    # deliberately leaves the slot unset; preserve that distinction locally.
    plan["deployment_authorized"] = False
    plan["runtime_verified"] = False
    plan["limitations"] = [
        "Planning output only: no extraction, build, assembly or deployment occurred.",
        "No target slot is selected. Upstream's non-A/B wording does not describe this A/B phone.",
    ]
    for step in plan["steps"]:
        if step.get("name") == "emit_non_destructive_slot_plan":
            step["action"] = "Blocked: A/B phone, no target slot selected, no deployment authorized"
    (out / "byof-plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    subprocess.run([sys.executable, "scripts/check_hygiene.py"], cwd=ROOT, check=True)
    print("Source/profile checks passed. BYOF output is a plan; boot and drivers remain unverified.")


if __name__ == "__main__":
    main()
