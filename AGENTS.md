# UniOHOS tapas development

Target Redmi Note 12 4G, tapas, Qualcomm SM6225/khaje. This workspace is an
experimental UniOHOS/OpenHarmony hardware adaptation, separate from the
commercial HarmonyOS 7 project in the sibling directory.

Read sources.lock.json and docs/HARDWARE.md before changing a hardware claim.
Keep source/configuration checks, kernel compilation, vendor ABI checks and
physical runtime evidence distinct. Stage 0 is the intended first milestone,
not a claim that early boot has succeeded. Do not mark a device working based
on Android operation or a green CI workflow.

Keep upstream checkouts pinned and pristine. Put local dumps, identifiers,
vendor binaries and reports in ignored local/ or out/. Never upload vendor
modules, firmware, private device state or authentication data as CI artifacts.
No flashing, partition writes, rebooting or mounted-system changes are authorized
by source development. Do not introduce success stubs for unavailable hardware.

Run python3 scripts/validate.py and python3 -B -m unittest discover -s tests -v.
Kernel builds are manual and baseline-only until an OHOS integration is reviewed.
