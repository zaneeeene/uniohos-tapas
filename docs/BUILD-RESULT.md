# First Android kernel baseline

The [first kernel job](https://github.com/zaneeeene/uniohos-tapas/actions/runs/47773862336)
compiled an ARM64 kernel and four source-built modules on a standard GitHub
Ubuntu runner. The final job result is failure because the subsequent ABI gate
did not pass. This is **Android kernel compilation evidence**, not a UniOHOS
boot or a complete operating system.

| Item | Observed result |
| --- | --- |
| Recipe | `8443d39e45d8d8a4a8488cefd365d9f586c84318` |
| Kernel source | `7770b42210590781e12160fcb0375ec960cd8bb7`, pinned in `sources.lock.json` |
| Compiler | AOSP Clang/LLD 14.0.7, `r450784e` |
| Image release | `5.15.202+`, read from the compiled Image banner |
| Image size | 42,969,600 bytes, about 41 MiB |
| Image SHA-256 | `f027be64f9d5c936356723efdef63b26359f3b9aa6423a0d8d2f8ebe7251357d` |
| Source-built modules archive | 85,004 bytes; contains four GPL kernel modules, not vendor drivers |
| Downloaded artifact directory | About 71 MiB, including diagnostics and symbol tables |
| Artifact integrity | All five entries in `SHA256SUMS` verified after download |
| UniOHOS integration / physical boot | Neither performed |

The original `kernel.release` artifact was queried before the build refreshed
its configuration cache and reports the old `-Ecstasy-v1.2` suffix. The Image
banner and module installation log establish the actual `5.15.202+` release.
The build script now records the generated release after compilation.

## Driver evidence and remaining unknowns

The first gate parsed all 497 public reference files. Its 1,688 incompatibility
findings came from 853 duplicate provider pairs and 835 ambiguous references;
none was a CRC mismatch. The repository contains multiple driver variants.
The corrected selector uses normal boot load lists and hard dependencies,
excluding recovery-only modules and the recorded system-module alternatives.
The [corrected reference check](https://github.com/zaneeeene/uniohos-tapas/actions/runs/47778795036)
reused the checksum-verified compiled artifact without another kernel build.
It parsed **323 selected modules** and matched **18,265 of 18,267 symbol
references**, with no provider conflicts or CRC mismatches. The remaining two
references lack import CRCs, so the check exits with **unverifiable** status;
the workflow failure preserves that incomplete evidence.

An offline scan of this phone's accessible vendor and system module directories
parsed 238 modules and compared **13,121 CRC references, all matching**. This
provider inventory is explicitly partial: 428 references still require
providers outside those directories, including early ramdisk modules. No
absence-based incompatibility is inferred from that incomplete inventory.
The raw report and device files remain local and are not published.

Two imports also lack expected CRC values in both the public reference and
accessible phone modules: `btpower` importing `cnss_utils_update_device_type`,
and `nxp-nci` importing `get_client_env_object`. Their symbol ABI cannot be
established by this checker. The verdict remains **unverifiable**, even when
all available comparisons match. This does not prove vermagic, CFI, structure
layout, signature, load-order or runtime compatibility.

The configuration audit records module loading, proc/sysfs, ConfigFS and the
candidate USB ACM/FunctionFS options as built in. `CONFIG_DEVTMPFS` is disabled.
A future early-init implementation must supply device nodes explicitly or
review enabling devtmpfs, followed by the necessary compatibility checks.
No Qualcomm USB controller or complete gadget setup has been verified.

Next work requires a consistent kernel/vendor/early-module/device-tree input
set, resolution of the missing ABI evidence, and the [Stage-0 source work](STAGE0.md).
There is no OpenHarmony rootfs, working display or deployment result in this
milestone. The kernel now has a local boot-container package, described below.

## Local boot-image package

`dist/boot.img` packages the same compiled kernel as a standard Android boot v4
container, using the local reference's layout: 4,096-byte alignment, empty
cmdline and zero boot ramdisk. Its ramdisk and device-specific inputs remain in
the separate `init_boot.img` and `vendor_boot.img`; they were not merged into
this container. The reference/current-phone pairing remains unverified.

The image is **100,663,296 bytes (96 MiB)**, matching the reference file size.
Its SHA-256 is
`71f25614c6a3dbecf70d1854ce9b0452fe02ed2a1be9485382a8b326580fbca9`.
`dist/boot.img.sha256` and ignored `dist/boot-packaging.json` record integrity
and input/tool provenance. The local reproducible recipe is
`out/boot-packaging/package_boot.py`; it refuses an existing final output.

Packaging used AOSP `platform/system/tools/mkbootimg` at
`6cb944b82c819b691bc21d8228e155f1db07a446` and installed `avbtool 1.4.0`.
A fresh unsigned (`NONE`) SHA-256 AVB hash footer replaces the old digest;
old signature blobs, fingerprint and security-patch properties were not copied.
The v4 header reports zero boot-signature bytes. No OEM or GKI signature or
external verified-boot-chain trust is established.

Round-trip extraction recovered the exact kernel SHA-256, and the generated
header, payload bounds and AVB hash/footer passed offline verification. Hashes
confirmed the three reference/companion images were unchanged. This is packaging
evidence only: vendor compatibility, current partition geometry, physical boot
and UniOHOS/OpenHarmony integration remain unverified. No phone writes occurred.
The binary and its local metadata remain ignored and are not published in Git.
