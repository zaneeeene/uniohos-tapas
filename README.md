# UniOHOS for Redmi Note 12 4G (`tapas`)

An experimental Qualcomm SM6225/khaje device adaptation. The first milestone is
a reproducible Android 13 / Linux 5.15 kernel baseline and an offline check of
vendor-module compatibility. **No UniOHOS/OpenHarmony system has booted and no
flashable system is available.** See [hardware status](docs/HARDWARE.md).

The [first kernel baseline compiled successfully](docs/BUILD-RESULT.md).
Driver compatibility remains unverified, and the complete OS is not built.

This is a separate source project from commercial Huawei HarmonyOS 7 and from
the Eclipse Oniro distribution. It consumes pinned UniOHOS tools and references;
it is not an upstream-supported UniOHOS device.

## Run source checks from Termux or Linux

Requires Python 3.9+, Git and a host C compiler (`cc`, or `CC=clang`). Small upstream tool checkouts go in ignored
`upstream/`; large kernel/toolchain/module checkouts require explicit requests.

```sh
python3 scripts/fetch_sources.py
python3 -B scripts/validate.py
python3 -B -m unittest discover -s tests -v
python3 -B scripts/test_stage0.py
```

The profile validator checks schema fields. `out/byof-plan.json` describes
future work; it does not perform extraction, compile an OS, or deploy anything.
No A/B target slot is selected. Device controls and runtime claims remain false.

Optional read-only inventory of local reference images and running kernel
features, stored only in ignored `local/preflight.json`:

```sh
python3 scripts/preflight.py --images ../tapas
```

Input hashes identify files, not compatibility with the running phone. Full
vendor and odm images are still needed for a consistent local BYOF input set.

## GitHub Actions

`Source and device-profile checks` runs the same source checks on Ubuntu.
`kernel.yml` is a **manual** Linux x86-64 build workflow. It fetches pinned
kernel, AOSP compiler and community comparison modules from `sources.lock.json`.
No paid runner, system-image build, auto-flashing or image publication is set up.

The kernel workflow produces an ARM64 `Image`, configuration, symbol table and
diagnostics. These are an Android baseline, not an integrated UniOHOS kernel.
The module gate evaluates a *public reference module set*, not a dump verified
against the running phone. It selects the normal `vendor_ramdisk` and
`vendor_dlkm` load lists and their hard dependencies. Recovery-only files and
the explicit `system_dlkm` zram/zsmalloc alternatives remain outside this
candidate provider set; the selection report records that choice. Soft
dependencies and runtime loading remain unverified. Compatibility failures or
ambiguous reference providers are retained as failures; a compiled `Image`
alone is not readiness to flash. Vendor module bytes are never included in
this project's artifacts.

`abi.yml` manually reuses a completed kernel run's artifact to check the selected
public modules without rebuilding the kernel. It verifies the source lock and
artifact checksums, fetches only the module reference and publishes diagnostics.
Unknown CRCs keep the gate unverified. For a local scan that lacks early-boot
providers, `check_vendor_abi.py --partial-providers` explicitly marks missing
providers as unknown and prevents a passing verdict.

Standard hosted disk and RAM are tight: the workflow checks space and bounds
build parallelism. A full OpenHarmony userspace build remains a separate task.
GitHub-hosted jobs have a six-hour execution limit. Kernel CI is manual so a
source edit does not automatically spend a full build's compute quota.

## Porting order

The [Stage-0 source plan](docs/STAGE0.md) records the next small adaptation
milestone and the upstream assumptions that need changing for Tapas.
The initial C slot and required-module policies now compile and pass host tests.
An offline probe checks explicit slot declarations, dependency graphs and basic
kernel options; it performs no kernel module loading or runtime handoff.

1. Compile the pinned baseline and inspect ABI results; pair a reproducible
   kernel with the exact current vendor/module/DT input set.
2. Integrate required OpenHarmony kernel interfaces while retaining that ABI.
3. Adapt early init and Qualcomm USB logging, logical partition mounts and
   boot packaging; verify bootloader state and restore inputs before testing.
4. Supply a compatible OpenHarmony rootfs, then implement display/input and
   Adreno graphics integration before the remaining hardware services.

UniOHOS's public builder currently generates specifications and plans rather
than assembling a complete rootfs. Neither a green profile check nor an Android
baseline compile completes these steps. Physical testing requires a deliberate
device-test request; these development tools do not write phone partitions.

## References and licensing

- [UniOHOS builder](https://github.com/UniOHOS/builder): schema validation and planning.
- [UniOHOS GKI SDK](https://github.com/UniOHOS/gki-sdk): offline kernel/module tools.
- [UniOHOS core](https://github.com/UniOHOS/core): runtime adaptation references, currently tested on `dijun`.
- [Community SM6225 kernel](https://github.com/SM6225-Android-Playground/kernel_common-android13-5.15-lts).
- [Community tapas module reference](https://github.com/SM6225-Android-Playground/android_device_xiaomi_tapas-kernel).
- [Experimental tapas Droidian packaging](https://github.com/Sype0/linux-android-xiaomi-tapas): background on the 5.15 GKI/Halium route; not a validated boot result.

All source selections are pinned in [sources.lock.json](sources.lock.json).
New adaptation tools are Apache-2.0; files with another SPDX identifier and fetched
upstream code and kernel/module inputs retain their indicated licenses. Proprietary
firmware, device dumps, calibration data and authentication data stay outside
the source tree and CI artifacts.
