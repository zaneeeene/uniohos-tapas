# Redmi Note 12 4G (`tapas`) bring-up status

This workspace starts a **UniOHOS Stage-0 attempt** for Qualcomm SM6225
(Snapdragon 685 / `khaje`), ARM64, with an Adreno 610 GPU. Stage 0 has **not**
passed: no UniOHOS image has booted, no early PID1 logging has been tested,
and no rollback test has been performed. There is no flashable system here.

The selected starting point is the Android 13 vendor ABI and a proposed Linux
5.15 Android kernel baseline. The exact source candidate is
[`SM6225-Android-Playground/kernel_common-android13-5.15-lts`](https://github.com/SM6225-Android-Playground/kernel_common-android13-5.15-lts/tree/7770b42210590781e12160fcb0375ec960cd8bb7),
branch `r34`, commit `7770b42210590781e12160fcb0375ec960cd8bb7`. The first
GitHub Actions run compiled its ARM64 Android baseline successfully; see the
[build result](BUILD-RESULT.md). Compatibility with the complete current vendor
set remains unverified. OpenHarmony kernel integration has not been applied.

The device geometry and SoC specifications are corroborated by the
[public Tapas Android device configuration](https://github.com/AliHasan7671/android_device_xiaomi_tapas/blob/16/README.md).
They describe hardware, not UniOHOS support. Android operation does not establish
that any subsystem works under a new kernel or OpenHarmony userspace.

| Subsystem | UniOHOS runtime status | Work required before claiming support |
| --- | --- | --- |
| Kernel and boot chain | Unverified | Compile the exact baseline, check module ABI, and develop a reviewed early-init image |
| Vendor modules and device tree | Unverified | Inventory the current matching kernel/modules/DTBs and verify their symbol, structure and load dependencies |
| USB console and early logs | Unverified | Adapt Qualcomm ConfigFS/controller setup and establish observable early boot |
| UFS, logical partitions and data | Unverified | Verify partition geometry, early storage modules and a mount plan without relying on Android's init |
| Display, 1080 x 2400 AMOLED, up to 120 Hz | Unverified | Implement a Qualcomm display HDI/VDI and validate buffers, sync and modes |
| Adreno 610 graphics | Unverified | Evaluate a compatible Bionic graphics bridge; CPU llvmpipe is only a proposed fallback |
| Touch and buttons | Unverified | Inventory the actual panel/input variants and wire the OpenHarmony input stack |
| WLAN and Bluetooth | Unverified | Validate drivers/firmware loading and implement or adapt service interfaces |
| Audio and haptics | Unverified | Implement Qualcomm audio routing/HDI and validate board-specific amplifiers and vibration |
| Camera | Unverified | Adapt the Qualcomm camera userspace and OpenHarmony camera interface |
| Cellular calls, SMS and mobile data | Unverified | Implement a Qualcomm radio bridge and validate modem interaction |
| GNSS and sensors | Unverified | Inventory hardware variants and adapt service interfaces |
| Fingerprint and secure services | Unverified | Identify the sensor/TEE boundary and implement an authenticated interface |
| Charging, thermals and battery reporting | Unverified | Validate actual board drivers and implement power service integration |
| SELinux and permissions | Unverified | Build a device policy and verify its behavior; desired policy flags are not test results |
| Suspend, resume and standby | Unverified | Measure repeated suspend/resume and idle power under UniOHOS |

## Recipe interpretation

[`device.yaml`](../devices/xiaomi/tapas/device.yaml) conforms to the pinned
UniOHOS builder schema. Schema validation checks field shapes and policy
declarations; it does not compile a kernel, supply a system rootfs, prove module
compatibility or test hardware. `engineering_stage: stage-0` selects the current
work phase. The explicit `stage0_not_booted` and verification fields record that
its exit criteria have not been met.

The required `kernel.tag` field contains an exact commit selector because this
candidate has no selected release tag. `bsp_repo: local:devices/xiaomi/tapas`
names this local profile; it does not advertise a registered or implemented
upstream Qualcomm BSP. A target slot is intentionally unselected.

The pinned upstream `byof-plan` command incorrectly labels an A/B recipe with
an unselected target slot as a "non-A/B target partition layout" in its last
step. The recipe's `ab_slots: true` remains authoritative. That generated text
is a planner limitation and must not determine a partition or deployment plan.

Display density 480 is an initial logical UI setting, not a measured UniOHOS
result. The graphics bridge name marks an unimplemented component. llvmpipe is
a candidate requiring a compatible system build and display path. The generic
UniOHOS Mali/G925/XRING defaults have not been imported into this device recipe.
No Linux 6.18 artifacts are selected for this baseline.

The sidecar is disabled, with no implemented services. API 33 describes the
Android 13 vendor base being investigated; it does not certify compatibility
between its libraries and OpenHarmony. The SELinux settings and 1% standby CPU
budget are future acceptance targets. No enforcement, standby, charge-bypass,
LTPO, DP output or Android-container capability is asserted. The
[`capabilities.json`](../devices/xiaomi/tapas/capabilities.json) controls stay
disabled until implemented and tested.

Partition lists are conditional protection and future input requirements, not a
verified GPT inventory. Logical names require local slot resolution. No phone
writes are enabled or authorized by this recipe, and no OEM partition images,
firmware, serials, calibration data or device captures belong in this Git tree.

## Next acceptance evidence

The first evidence needed is a private, consistent inventory of the currently
running 5.15 kernel, vendor modules, boot layout and selected device trees.
The proposed source must compile and pass ABI checks against that inventory.
Only then can a minimal early-init candidate be reviewed for a separately
authorized physical boot test. A stable early console and verified rollback
would meet the initial Stage-0 exit criteria; they would still not prove an
OpenHarmony system boot or any hardware service.
